"""The host only probes files and installed voice tokens. Models load in the worker."""
from pathlib import Path
import sys

import storage
from storage import StudioError, digest, read, safe

TOKENS = r"SOFTWARE\Microsoft\Speech\Voices\Tokens"
TRANSCRIPT = ("The rain had stopped by morning. Beyond the last row of houses, "
              "a single light still burned in the old observatory.")


def voices():
    import winreg
    result = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, TOKENS) as directory:
            for i in range(winreg.QueryInfoKey(directory)[0]):
                name = winreg.EnumKey(directory, i)
                with winreg.OpenKey(directory, name + r"\Attributes") as attributes:
                    label = winreg.QueryValueEx(attributes, "Name")[0]
                result["windows:" + name] = f"{label}   ·   Windows"
    except OSError:
        pass
    config = read(storage.DATA / "qwen.json", {})
    if config.get("portable"):
        root = Path(config["portable"])
        if (executable("qwen:Mira").is_file() and
                (model_path(root) / "model.safetensors").is_file() and
                (root / "ComfyUI/custom_nodes/ComfyUI-Qwen-TTS/qwen_tts").is_dir()):
            for name in ("Mira", "Rowan"):
                if safe(storage.DATA / "voices" / (name + ".wav")).is_file():
                    result["qwen:" + name] = f"{name}   ·   Qwen 3 GPU"
    return result


def executable(voice):
    if voice.startswith("qwen:"):
        return Path(read(storage.DATA / "qwen.json")["portable"]) / "python_embeded/python.exe"
    return Path(sys.executable)


def model_path(root):
    managed = storage.MODELS_DIR / "qwen-tts" / "Qwen3-TTS-12Hz-1.7B-Base"
    if (managed / "model.safetensors").is_file():
        return managed
    return root / "ComfyUI/models/qwen-tts/Qwen3-TTS-12Hz-1.7B-Base"


def anchor(voice):
    if voice not in {"qwen:Mira", "qwen:Rowan"}:
        raise StudioError("Choose an installed narrator.")
    return safe(storage.DATA / "voices" / (voice.split(":")[1] + ".wav"))


def identity(voice):
    if not voice.startswith("qwen:"):
        return "sapi-1:" + voice
    model = model_path(Path(read(storage.DATA / "qwen.json")["portable"])) / "model.safetensors"
    return f"qwen-1:{voice}:{model.stat().st_mtime_ns}:{digest(anchor(voice))}"


def session_key(job):
    """Settings that require a different process. Voice prompts can share one model."""
    if (job["action"] != "render" or not job["voice"].startswith("qwen:")
            or not job["prefs"].get("keep_gpu", True)):
        return None
    music_cfg = job["prefs"].get("music")
    if (isinstance(music_cfg, dict) and music_cfg.get("engine") == "acestep"
            and (job.get("mix_music") or (job.get("only") is None and music_cfg.get("enabled")))):
        # Retire any resident Qwen worker before an ACE-Step 1.5 GPU run so VRAM never collides.
        return None
    root = Path(read(storage.DATA / "qwen.json")["portable"])
    model = (model_path(root) / "model.safetensors").resolve()
    stat = model.stat()
    return (job["key"], str(root.resolve()), str(model), stat.st_size, stat.st_mtime_ns,
            job["prefs"].get("gpu_graphs", True))


class WindowsSpeech:
    def __init__(self, name):
        import win32com.client.dynamic as com
        self.com = com
        self.synth = com.Dispatch("SAPI.SpVoice")
        token = com.Dispatch("SAPI.SpObjectToken")
        token.SetId("HKEY_LOCAL_MACHINE\\" + TOKENS + "\\" + name.split(":", 1)[1])
        self.synth.Voice = token

    def speak(self, text, target, seed):
        stream = self.com.Dispatch("SAPI.SpFileStream")
        stream.Format.Type = 22  # SAFT22kHz16BitMono
        stream.Open(str(target), 3, False)
        try:
            self.synth.AudioOutputStream = stream
            self.synth.Speak(text, 16)  # SVSFIsNotXML: never execute markup from a PDF.
        finally:
            stream.Close()


class QwenSpeech:
    def __init__(self, name, accelerate=True):
        root = Path(read(storage.DATA / "qwen.json")["portable"])
        sys.path.insert(0, str(root / "ComfyUI/custom_nodes/ComfyUI-Qwen-TTS"))
        import torch
        if not torch.cuda.is_available() or torch.cuda.mem_get_info()[0] < 8 * 2**30:
            raise StudioError("Qwen needs 8 GB of free GPU memory. Close other GPU jobs or choose Windows.")
        from qwen_tts import Qwen3TTSModel
        self.model = Qwen3TTSModel.from_pretrained(
            str(model_path(root)), device_map="cuda:0", dtype=torch.bfloat16,
            attn_implementation="sdpa", local_files_only=True)
        self.prompts = {}
        self.select(name, identity(name))
        with torch.inference_mode():
            self.fast_path = None
            self.backend = "Qwen standard"
            if accelerate:
                from qwen_fast import enable
                self.fast_path, self.backend = enable(getattr(self.model.model, "talker", None))

    def select(self, name, fingerprint):
        """Bound the prompt cache to one current reference per installed narrator."""
        cached = self.prompts.get(name)
        if cached is None or cached[0] != fingerprint:
            import torch
            import soundfile as sf
            audio = sf.read(str(anchor(name)), dtype="float32")
            with torch.inference_mode():
                prompt = self.model.create_voice_clone_prompt(ref_audio=audio, ref_text=TRANSCRIPT)
            self.prompts[name] = (fingerprint, prompt)
        self.prompt = self.prompts[name][1]

    @property
    def accelerated(self):
        return self.fast_path is not None

    def speak(self, text, target, seed):
        import torch
        import numpy as np
        import soundfile as sf
        import narration_qa
        budget = narration_qa.token_budget(text, voice="qwen:Mira")

        def generate():
            torch.manual_seed(seed)
            waves, rate = self.model.generate_voice_clone(
                text=text, language="English", voice_clone_prompt=self.prompt, max_new_tokens=budget)
            wave = waves[0]
            if (not len(wave) or not np.isfinite(wave).all()
                    or len(wave) >= (budget - 2) * rate / 12.5):
                raise StudioError("Qwen did not finish this passage. Shorten the passage or choose another voice.")
            return wave, rate

        with torch.inference_mode():
            retry = False
            try:
                wave, rate = generate()
            except (RuntimeError, TypeError, ValueError, StudioError, IndexError, KeyError):
                if not self.accelerated:
                    raise
                self.fast_path.restore()
                self.fast_path = None
                self.backend = "Qwen standard (GPU optimization stopped)"
                retry = True
            if retry:
                # Release the failing call's traceback and its tensors before retrying.
                torch.cuda.empty_cache()
                wave, rate = generate()
        sf.write(str(target), wave, rate, subtype="PCM_16")


def load(voice, accelerate=True):
    if not voice.startswith("qwen:") and voice not in voices():
        raise StudioError("The selected voice is missing. Select an installed voice.")
    return QwenSpeech(voice, accelerate=accelerate) if voice.startswith("qwen:") else WindowsSpeech(voice)
