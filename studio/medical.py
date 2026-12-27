"""English narration prompts. Only built-in cues can be enabled by glossary evidence."""
import re

# Independent, editable TTS prompts. A guide entry alone never enables automation.
# See docs/12-Pronunciations.md for sources and the voice comparison.
GUIDE = {
    # Organization, chemistry and cells
    "anatomy": "uh-nat-uh-mee",
    "physiology": "fizz-ee-oll-uh-jee",
    "homeostasis": "hoh-mee-oh-stay-sis",
    "anabolism": "an-ab-uh-liz-um",
    "catabolism": "kuh-tab-uh-liz-um",
    "metabolism": "muh-tab-uh-liz-um",
    "peritoneum": "pair-ih-tuh-nee-um",
    "pleura": "ploor-uh",
    "anion": "an-eye-un",
    "cation": "cat-eye-un",
    "enzyme": "en-zyme",
    "autophagy": "aw-toff-uh-jee",
    "chromatin": "kroh-muh-tin",
    "chromosome": "kroh-muh-sohm",
    "cytoplasm": "sigh-toh-plaz-um",
    "endocytosis": "en-doh-sigh-toh-sis",
    "exocytosis": "ek-soh-sigh-toh-sis",
    "cilia": "sill-ee-uh",
    "flagellum": "fluh-jell-um",
    "flagella": "fluh-jell-uh",
    "mitochondria": "my-tuh-kahn-dree-uh",
    "mitochondrion": "my-tuh-kahn-dree-un",
    "mitosis": "my-toh-sis",
    "nucleus": "noo-klee-us",
    "nuclei": "noo-klee-eye",
    "apoptosis": "ay-pop-toh-sis",
    # Tissues, skin and support
    "histology": "hiss-toll-uh-jee",
    "epithelium": "ep-ih-thee-lee-um",
    "endothelium": "en-doh-thee-lee-um",
    "atrophy": "at-ruh-fee",
    "dermis": "der-miss",
    "epidermis": "ep-uh-der-miss",
    "eczema": "ek-suh-muh",
    "keratin": "kair-uh-tin",
    "melanin": "mel-uh-nin",
    "melanocyte": "muh-lan-uh-site",
    "osteoporosis": "oss-tee-oh-puh-roh-sis",
    "ossification": "oss-ih-fih-kay-shun",
    "periosteum": "perry-oss-tee-um",
    "osteocyte": "oss-tee-oh-site",
    "osteocytes": "oss-tee-oh-sites",
    "osteoblast": "oss-tee-oh-blast",
    "osteoclast": "oss-tee-oh-clast",
    "osteoclasts": "oss-tee-oh-clasts",
    "diaphysis": "dye-aff-uh-sis",
    "epiphysis": "ih-piff-uh-sis",
    "lacunae": "luh-koo-nee",
    "canaliculi": "kan-uh-lik-yuh-lye",
    "trabeculae": "truh-beck-yuh-lee",
    "vertebra": "vur-tuh-bruh",
    "vertebrae": "vur-tuh-bray",
    "coccyx": "cock-sicks",
    "mandible": "man-duh-bul",
    "sternum": "stur-num",
    "scapula": "skap-yuh-luh",
    "clavicle": "klav-ih-kul",
    "humerus": "hyoo-muh-rus",
    "femur": "fee-mur",
    "tibia": "tib-ee-uh",
    "patella": "puh-tell-uh",
    "acetabulum": "ass-uh-tab-yuh-lum",
    "ischium": "iss-kee-um",
    "ilium": "illy-um",
    "phalanges": "fuh-lan-jeez",
    "meniscus": "muh-niss-kus",
    "menisci": "muh-niss-kye",
    "ligament": "lig-uh-ment",
    "cartilage": "kar-tuh-lij",
    "actin": "ack-tin",
    "myosin": "my-uh-sin",
    "diaphragm": "dye-uh-fram",
    # Nervous system, senses and hormones
    "acetylcholine": "uh-see-tul-koh-leen",
    "myelin": "my-uh-lin",
    "neuron": "noor-on",
    "axon": "ack-son",
    "synapse": "sigh-naps",
    "cerebellum": "sair-uh-bell-um",
    "cerebrum": "suh-ree-brum",
    "hippocampus": "hip-uh-kam-pus",
    "hypothalamus": "high-poh-thal-uh-muss",
    "thalamus": "thal-uh-muss",
    "amygdala": "uh-mig-duh-luh",
    "precentral": "pre-central",
    "disinhibition": "dis-inhibition",
    "cortices": "cortisees",
    "plexuses": "plexusses",
    "meninges": "muh-nin-jeez",
    "medulla": "muh-dull-uh",
    "medulla oblongata": "muh-dull-uh ob-long-gah-tuh",
    "ganglion": "gang-glee-un",
    "ganglia": "gang-glee-uh",
    "gyri": "jye-rye",
    "proprioception": "proh-pree-uh-sep-shun",
    "proprioceptor": "proh-pree-uh-sep-ter",
    "proprioceptors": "proh-pree-uh-sep-ters",
    "cochlea": "koh-klee-uh",
    "cornea": "kor-nee-uh",
    "macula": "mack-yuh-luh",
    "pituitary": "pih-too-uh-tair-ee",
    "thyroid": "thigh-royd",
    "epinephrine": "ep-uh-nef-rin",
    "norepinephrine": "nor-ep-ih-nef-rin",
    "aldosterone": "al-doss-tuh-rohn",
    "insulin": "in-suh-lin",
    "cortisol": "kor-tuh-zol",
    "oxytocin": "ock-sih-toh-sin",
    "prolactin": "proh-lack-tin",
    "progesterone": "proh-jess-tuh-rohn",
    "testosterone": "tess-toss-tuh-rohn",
    "hyperthyroidism": "high-per-thigh-royd-iz-um",
    "hypothyroidism": "high-poh-thigh-royd-iz-um",
    "hyperglycemia": "high-per-gly-see-mee-uh",
    "hypoglycemia": "high-poh-gly-see-mee-uh",
    # Blood and circulation
    "hemoglobin": "hee-muh-gloh-bin",
    "erythrocyte": "eh-rith-roh-site",
    "erythrocytes": "eh-rith-roh-sites",
    "leukocyte": "loo-kuh-site",
    "leukocytes": "loo-kuh-sites",
    "eosinophil": "ee-uh-sin-uh-fil",
    "eosinophils": "ee-uh-sin-uh-fils",
    "basophils": "baz-uh-fils",
    "neutrophil": "noo-truh-fil",
    "neutrophils": "noo-truh-fils",
    "lymphocyte": "lim-fuh-site",
    "lymphocytes": "lim-fuh-sites",
    "monocyte": "mon-uh-site",
    "coagulation": "koh-ag-yuh-lay-shun",
    "chordae tendineae": "cordy ten-din-ee-ee",
    "venae cavae": "vee-nee kay-vee",
    "vena cava": "vee-nuh kay-vuh",
    "Purkinje": "per-kin-gee",
    "sinoatrial": "sigh-no-atrial",
    "atrioventricular": "ay-tree-oh-ven-trick-yuh-ler",
    "systole": "siss-tuh-lee",
    "diastole": "dye-ass-tuh-lee",
    "ischemia": "is-key-me-uh",
    "myocardial": "my-oh-kar-dee-ul",
    "anastomoses": "uh-nass-tuh-moh-sees",
    "anastomosis": "uh-nass-tuh-moh-sis",
    "aorta": "ay-or-tuh",
    "auricle": "or-ih-kul",
    "auricles": "or-ih-kulz",
    "atrium": "ay-tree-um",
    "atria": "ay-tree-uh",
    "atrial": "ay-tree-ul",
    "ventricle": "ven-trih-kul",
    "ventricular": "ven-trick-yuh-ler",
    "septum": "sep-tum",
    "pericardium": "pair-ih-kar-dee-um",
    "myocardium": "my-oh-kar-dee-um",
    "epicardium": "ep-ih-kar-dee-um",
    "endocardium": "en-doh-kar-dee-um",
    "cardiomyopathy": "kar-dee-oh-my-op-uh-thee",
    "electrocardiogram": "ih-lek-troh-kar-dee-oh-gram",
    "arrhythmia": "uh-rith-mee-uh",
    "autorhythmicity": "auto-rith-missity",
    "bradycardia": "bray-dee-cardia",
    "tachycardia": "tack-ih-kar-dee-uh",
    "auscultation": "aw-skul-tay-shun",
    "sphygmomanometer": "sfig-moh-muh-nom-uh-ter",
    "capillary": "kap-uh-lair-ee",
    "arteriole": "ar-teer-ee-ohl",
    "venule": "veen-yool",
    "angiogenesis": "an-jee-oh-jen-uh-sis",
    "arteriosclerosis": "ar-teer-ee-oh-skluh-roh-sis",
    "atherosclerosis": "ath-uh-roh-skluh-roh-sis",
    "baroreceptor": "bair-oh-rih-sep-ter",
    "baroreceptors": "bair-oh-rih-sep-ters",
    "hypertension": "high-per-ten-shun",
    "hypoxia": "high-pock-see-uh",
    "vasoconstriction": "vay-zoh-kun-strik-shun",
    "vasodilation": "vay-zoh-dye-lay-shun",
    # Immunity and respiration
    "antigen": "an-tih-jen",
    "antibody": "an-tee-bod-ee",
    "cytokine": "sigh-toh-kine",
    "cytokines": "sigh-toh-kines",
    "histamine": "hiss-tuh-meen",
    "phagocytosis": "fag-uh-sih-toh-sis",
    "phagocyte": "fag-oh-site",
    "macrophage": "mack-roh-fayj",
    "immunoglobulin": "im-yuh-noh-glob-yuh-lin",
    "lymphatic": "lim-fat-ik",
    "thymus": "thigh-muss",
    "pharynx": "fair-inks",
    "oropharynx": "or-oh-fair-inks",
    "larynx": "lair-inks",
    "laryngeal": "luh-rin-jee-ul",
    "epiglottis": "ep-uh-glot-iss",
    "trachea": "tray-kee-uh",
    "bronchus": "brong-kus",
    "bronchi": "bronk-eye",
    "bronchiole": "brong-kee-ohl",
    "bronchioles": "brong-kee-ohlz",
    "alveoli": "al-vee-uh-lye",
    "alveolus": "al-vee-uh-lus",
    "apnea": "ap-nee-uh",
    # Digestion, kidneys and development
    "duodenum": "doo-uh-dee-num",
    "esophagus": "ih-sah-fuh-gus",
    "jejunum": "jih-joo-num",
    "ileum": "illy-um",
    "cecum": "see-kum",
    "pancreas": "pang-kree-us",
    "chyme": "kyme",
    "peristalsis": "pair-ih-stall-sis",
    "glycolysis": "gly-koll-uh-sis",
    "glomerulus": "gluh-mur-yuh-lus",
    "glomeruli": "gluh-mur-yuh-lye",
    "nephron": "nef-ron",
    "nephrons": "nef-ronz",
    "calyces": "kay-lih-seez",
    "ureter": "yoo-ree-ter",
    "urethra": "yoo-ree-thruh",
    "diuresis": "dye-yuh-ree-sis",
    "angiotensin": "an-jee-oh-ten-sin",
    "hyperkalemia": "high-per-kuh-lee-mee-uh",
    "hypokalemia": "high-poh-kuh-lee-mee-uh",
    "ovary": "oh-vuh-ree",
    "uterus": "yoo-ter-us",
    "oocyte": "oh-oh-site",
    "oocytes": "oh-oh-sites",
    "corpus luteum": "kor-pus loo-tee-um",
    "epididymis": "ep-ih-did-uh-miss",
    "areola": "uh-ree-uh-luh",
    "meiosis": "my-oh-sis",
    "placenta": "pluh-sen-tuh",
    "embryo": "em-bree-oh",
    "allele": "uh-leel",
    "zygote": "zye-goht",
    "blastocyst": "blas-tuh-sist",
}
GUIDED = {name.casefold(): name for name in GUIDE}

# Use only tested defaults and require evidence in the book's own glossary.
# Singular/plural relationships are explicit. No suffix stripping or fuzzy matching.
_QWEN = {k: GUIDE[k] for k in ("vena cava", "venae cavae", "chordae tendineae", "Purkinje",
                               "sinoatrial", "bronchi")}
_WINDOWS = {k: GUIDE[k] for k in ("Purkinje", "chyme", "ischemia", "anastomoses", "bradycardia")}
_WINDOWS["chordae tendineae"] = "cordy ten-dinny-e"
PROFILES = {
    "qwen:Mira": _QWEN,
    "qwen:Rowan": _QWEN,
    "windows:TTS_MS_EN-US_DAVID_11.0": {
        **_WINDOWS, **{k: GUIDE[k] for k in ("diastole", "precentral", "disinhibition",
                                           "cortices", "plexuses")},
    },
    "windows:TTS_MS_EN-US_ZIRA_11.0": _WINDOWS,
}
EVIDENCE = {
    "precentral": {"precentral gyrus", "precentral gyrus of the frontal cortex"},
    "cortices": {"cortex", "cerebral cortex"},
    "plexuses": {"plexus", "nerve plexus", "choroid plexus"},
    "vena cava": {"vena cava", "superior vena cava", "inferior vena cava"},
    "venae cavae": {"venae cavae", "superior vena cava", "inferior vena cava"},
    "Purkinje": {"purkinje", "purkinje fibers", "purkinje fiber"},
    "sinoatrial": {"sinoatrial", "sinoatrial node"},
    "bronchi": {"bronchus", "bronchi"},
    "anastomoses": {"anastomosis", "anastomoses"},
    "bradycardia": {"bradycardia", "cardiac cycle"},
}
ANCHORS = frozenset(("aorta", "pericardium", "epithelium", "systole", "diastole", "chordae tendineae",
                     "purkinje fibers", "ventricle", "capillary", "erythrocyte", "osteocyte", "hypothalamus",
                     "alveolus", "duodenum", "pancreas", "glomerulus", "tibia", "cerebellum", "vertebra"))

# A term and its definition are separated by a wide space in the extracted Key Terms
# blocks. Take only the label. A parenthesis can interrupt a phrase (e.g. SA node).
HEADWORD = re.compile(r"^([^\W\d_][\w'’() –-]{1,63}?) {2,}(?=\S)", re.M)
LABEL = re.compile(r"[^\W\d_][^\W_]*(?:[ ’'–-][^\W_]+){0,6}")


def glossary(book):
    names = {}
    for chapter in book["chapters"]:
        for row in chapter["rows"]:
            if row["kind"] != "terms":
                continue
            for label in HEADWORD.findall(row["raw"]):
                name = re.sub(r" ?\([^()]{1,24}\)", "", label).strip()
                if LABEL.fullmatch(name) and len(name) >= 3:
                    names.setdefault(name.casefold(), name)
    return names


def profile(names, voice):
    """Only switch on book-wide help when several independent anatomy terms agree."""
    if len(ANCHORS.intersection(names)) < 4:
        return {}
    return {name: cue for name, cue in PROFILES.get(voice, {}).items()
            if not EVIDENCE.get(name, {name.casefold()}).isdisjoint(names)}


def active(prefs):
    """Keep manual rules authoritative, even an exact-case or shorter manual rule."""
    if not prefs.get("auto_medical", True):
        return {}
    manual = {k.casefold() for k in prefs.get("replacements", {})}
    excluded = set(prefs.get("keep_original", ()))
    return {name: cue for name, cue in prefs.get("medical_profile", {}).items()
            if name not in excluded and not any(k in name.casefold() and
                re.search(r"(?<!\w)" + re.escape(k) + r"(?!\w)", name.casefold()) for k in manual)}


def automatic_changes(prefs, term, keep):
    """Update one exception without filling the personal pronunciation table."""
    skipped = set(prefs.get("keep_original", ()))
    if keep:
        skipped.add(term)
    else:
        skipped.discard(term)
    return {"keep_original": sorted(skipped)}
