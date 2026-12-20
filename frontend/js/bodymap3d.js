/* 3D Dual-Explanation Body Map (Offline Local Three.js + Real Open-Anatomy GLB + Anatomical Layer Slider + 2D Fallback) */
window.LanApp = window.LanApp || {};

(function (ns) {
  const MODEL_URL = "/static/models/human_body.glb";
  const ATLAS_URL = "/static/models/anatomy_atlas.glb";
  const THREE_SCRIPT_URL = "/js/vendor/three-bundle.min.js?v=20261216_30";
  let threeLoadPromise = null;

  function ensureThreeLoaded() {
    if (window.OncoThree) return Promise.resolve(window.OncoThree);
    if (threeLoadPromise) return threeLoadPromise;
    threeLoadPromise = new Promise((resolve, reject) => {
      const existing = document.querySelector(`script[src^="/js/vendor/three-bundle.min.js"]`);
      if (existing) {
        existing.addEventListener("load", () => resolve(window.OncoThree), { once: true });
        existing.addEventListener("error", () => reject(new Error("Failed to load 3D engine")), { once: true });
        return;
      }
      const s = document.createElement("script");
      s.src = THREE_SCRIPT_URL;
      s.async = true;
      s.onload = () => (window.OncoThree ? resolve(window.OncoThree) : reject(new Error("Three.js unavailable")));
      s.onerror = () => reject(new Error("Failed to load 3D engine"));
      document.head.appendChild(s);
    }).catch((err) => {
      threeLoadPromise = null;
      throw err;
    });
    return threeLoadPromise;
  }

  const SUBSITE_LABELS = {
    right_upper_lobe: "Right Upper Lobe (Lungs)",
    right_middle_lobe: "Right Middle Lobe (Lungs)",
    right_lower_lobe: "Right Lower Lobe (Lungs)",
    left_upper_lobe: "Left Upper Lobe (Lungs)",
    left_lower_lobe: "Left Lower Lobe (Lungs)",
    trachea_bronchi: "Trachea & Main Bronchi",
    left_breast_uoq: "Left Breast Upper Outer Quadrant",
    left_breast_inner: "Left Breast Inner Quadrant",
    right_breast_uoq: "Right Breast Upper Outer Quadrant",
    right_breast_inner: "Right Breast Inner Quadrant",
    axillary_lymph_nodes: "Axillary Lymph Nodes",
    chest_port: "Subclavicular Chemo Port & Catheter",
    right_hepatic_lobe: "Right Hepatic Lobe (Liver)",
    left_hepatic_lobe: "Left Hepatic Lobe (Liver)",
    gallbladder_biliary: "Gallbladder & Biliary Tract",
    stomach_fundus_body: "Stomach Fundus & Body",
    stomach_antrum: "Stomach Antrum & Pylorus",
    pancreas_head: "Pancreatic Head",
    pancreas_body_tail: "Pancreatic Body & Tail",
    ascending_colon: "Ascending Colon",
    transverse_colon: "Transverse Colon",
    descending_colon: "Descending Colon",
    sigmoid_colon: "Sigmoid Colon",
    rectum: "Rectum",
    kidney_left: "Left Kidney",
    kidney_right: "Right Kidney",
    bladder: "Urinary Bladder",
    prostate: "Prostate Gland",
    uterus_ovaries: "Uterus & Ovaries",
    brain_frontal: "Frontal Lobe (Brain)",
    brain_temporal: "Temporal Lobe (Brain)",
    brain_parietal: "Parietal Lobe (Brain)",
    brain_occipital: "Occipital Lobe (Brain)",
    cerebellum: "Cerebellum",
    thyroid: "Thyroid Gland",
    cervical_lymph_nodes: "Cervical Lymph Nodes & Neck",
    spleen: "Spleen",
    lymphatic_chain: "Lymphatic System & Marrow Chain",
  };

  const ORGAN_GROUP_TITLES = {
    lungs: "Lungs & Airways",
    breast: "Breast, Axilla & Port",
    liver: "Liver & Biliary",
    gi_upper: "Stomach & Pancreas",
    colon: "Colorectal Tract",
    pelvic_gu: "Kidneys & Pelvic GU",
    neuro_hn: "Brain, Thyroid & Neck",
    hematologic: "Spleen & Lymphatic Chain",
  };

  const FOCUS_KEY_TO_ATLAS = {
    lung: "lungs",
    breast: "breast",
    colorectal: "colon",
    liver: "liver",
    stomach: "gi_upper",
    prostate: "pelvic_gu",
    head_neck: "neuro_hn",
    brain: "neuro_hn",
    leukemia: "hematologic",
  };

  // Canonical 18 anatomical zones aligned to PainPinService.MESH_CLINICAL_MAP.
  // Coordinates reflect normalized BodyParts3D GLB mesh: height [-1.00, +1.00], centered X=0, facing +Z.
  const ZONES = [
    { zone: "head_neck", label: "Head & Neck / Oral", pos: [0, 0.80, 0.08] },
    { zone: "chest_central", label: "Central Chest / Sternum", pos: [0, 0.53, 0.12] },
    { zone: "chest_port_left", label: "Left Chest / Port Site", pos: [0.10, 0.56, 0.11] },
    { zone: "chest_port_right", label: "Right Upper Chest / Port Site", pos: [-0.10, 0.56, 0.11] },
    { zone: "ruq_abdomen", label: "Right Upper Abdomen (Under Ribs)", pos: [-0.08, 0.33, 0.12] },
    { zone: "luq_abdomen", label: "Left Upper Abdomen (Stomach)", pos: [0.08, 0.33, 0.12] },
    { zone: "pelvis_lower_abdomen", label: "Lower Abdomen / Pelvis", pos: [0, 0.10, 0.12] },
    { zone: "lumbar_spine", label: "Lower Back / Lumbar Spine", pos: [0, 0.25, -0.11] },
    { zone: "arm_left", label: "Left Arm / Shoulder", pos: [0.26, 0.38, 0.01] },
    { zone: "arm_right", label: "Right Arm / Shoulder", pos: [-0.26, 0.38, 0.01] },
    { zone: "hand_left_distal", label: "Left Hand & Fingers", pos: [0.33, -0.05, 0.02] },
    { zone: "hand_right_distal", label: "Right Hand & Fingers", pos: [-0.33, -0.05, 0.02] },
    { zone: "thigh_left", label: "Left Thigh / Hip", pos: [0.10, -0.24, 0.08] },
    { zone: "thigh_right", label: "Right Thigh / Hip", pos: [-0.10, -0.24, 0.08] },
    { zone: "calf_left", label: "Left Calf / Lower Leg", pos: [0.09, -0.64, -0.05] },
    { zone: "calf_right", label: "Right Calf / Lower Leg", pos: [-0.09, -0.64, -0.05] },
    { zone: "foot_left_distal", label: "Left Foot & Toes", pos: [0.10, -0.94, 0.09] },
    { zone: "foot_right_distal", label: "Right Foot & Toes", pos: [-0.10, -0.94, 0.09] },
  ];

  const ZONE_BY_ID = Object.fromEntries(ZONES.map((z) => [z.zone, z]));

  const PRESETS = {
    front: { pos: [0, 0.05, 3.2], target: [0, 0.0, 0] },
    back: { pos: [0, 0.14, -3.0], target: [0, 0.06, 0] },
    hands: { pos: [0, -0.04, 1.9], target: [0, -0.08, 0] },
    chest: { pos: [0.04, 0.50, 1.2], target: [0.04, 0.46, 0.03] },
  };

  // Cancer-Type Anatomical Auto-Focus Registry (Educational, Non-Diagnostic)
  const CANCER_ANATOMY_MAP = {
    lung: {
      key: "lung",
      focusTitle: "Lungs & Bronchial Tree",
      zoneLabel: "Thoracic Chest · Lungs, Bronchi & Trachea",
      aliases: ["lung", "nsclc", "sclc", "pulmonary", "bronch", "mesothelioma", "thoracic"],
      target_organ_mesh: ["lung_l", "lung_r", "bronchi", "trachea"],
      camera_preset: { pos: [0.02, 0.50, 1.32], target: [0.0, 0.48, 0.02], xray_opacity: 60 },
      patient_explanation:
        "Your lungs and airways bring oxygen into your bloodstream and clear carbon dioxide with each breath. Mild shortness of breath, dry cough, or chest tightness can happen during chemotherapy, immunotherapy, or radiation—pin your chest to track any changes.",
      clinician_explanation:
        "Primary thoracic target (bilateral lungs, bronchi, trachea); correlate pins with radiation pneumonitis, pleural effusion, infectious infiltrate, or immunotherapy pneumonitis alongside SpO2 floor (<92%) and fever alerts.",
    },
    breast: {
      key: "breast",
      focusTitle: "Chest Wall, Axilla & Chemo Port",
      zoneLabel: "Anterior Chest Wall · Axillary Basin & Subclavicular Port",
      aliases: ["breast", "ductal", "lobular", "her2", "tnbc", "mammary"],
      target_organ_mesh: ["chemo_port_assembly", "clavicle_l", "ribs_l", "ribs_r", "sternum"],
      camera_preset: { pos: [0.05, 0.48, 1.24], target: [0.04, 0.46, 0.04], xray_opacity: 45 },
      patient_explanation:
        "This area covers your chest wall, underarm lymph drainage nodes, and subcutaneous treatment port. Mild soreness or tightness can occur around a port or surgery site—watch for new warmth, redness, swelling, or arm heaviness.",
      clinician_explanation:
        "Monitor anterior chest wall/surgical bed, ipsilateral axillary drainage (lymphedema risk), and subclavicular port/SVC tract. Check thoracic pins for port erythema, thrombosis, or anthracycline-related chest symptoms.",
    },
    colorectal: {
      key: "colorectal",
      focusTitle: "Colon, GI Tract & Abdomen",
      zoneLabel: "Abdominal Cavity · Colon, Small Intestine & Stomach",
      aliases: ["colorectal", "colon", "rectal", "bowel", "gi", "gastrointestinal", "pancrea", "appendix"],
      target_organ_mesh: ["colon", "small_intestine", "stomach", "liver", "pancreas"],
      camera_preset: { pos: [0.0, 0.24, 1.28], target: [0.0, 0.22, 0.03], xray_opacity: 65 },
      patient_explanation:
        "Your colon and digestive tract absorb water and nutrients while moving food steadily through your abdomen. Cramping, bloating, or bowel changes are common during therapy—tap where discomfort centers so your team can guide safe relief.",
      clinician_explanation:
        "Abdominopelvic GI focus (colon, small bowel, stomach, hepatic flexure); correlate pins with chemotherapy mucositis/diarrhea, ileus or partial obstruction signs, and cumulative hepatotoxicity.",
    },
    liver: {
      key: "liver",
      focusTitle: "Liver & Hepatobiliary Region",
      zoneLabel: "Right Upper Quadrant (RUQ) · Liver & Gallbladder",
      aliases: ["liver", "hepat", "hcc", "biliary", "cholangio", "gallbladder"],
      target_organ_mesh: ["liver", "gallbladder"],
      camera_preset: { pos: [-0.08, 0.36, 1.18], target: [-0.04, 0.35, 0.03], xray_opacity: 60 },
      patient_explanation:
        "Your liver sits under your right ribs and helps process medications, nutrients, and fluids. A dull ache or fullness under your right ribs can occur during treatment—let your team know promptly if yellowing skin or sharp pain appears.",
      clinician_explanation:
        "Right upper quadrant hepatic/biliary parenchyma; monitor capsular stretch pain, LFT/bilirubin trend deltas, drug-induced liver injury (DILI), and ascites accumulation.",
    },
    stomach: {
      key: "stomach",
      focusTitle: "Stomach & Esophagus",
      zoneLabel: "Upper Left / Epigastric Region · Stomach & Esophagus",
      aliases: ["stomach", "gastric", "esophag"],
      target_organ_mesh: ["stomach", "esophagus"],
      camera_preset: { pos: [0.05, 0.38, 1.18], target: [0.03, 0.37, 0.03], xray_opacity: 60 },
      patient_explanation:
        "Your esophagus and stomach carry food into your upper abdomen and start digestion cleanly. Nausea, heartburn, early fullness, or swallowing irritation can occur during care—pin the area and note if drinking fluids feels hard.",
      clinician_explanation:
        "Epigastric / LUQ gastroesophageal focus; correlate burning or fullness pins with radiation esophagitis, gastritis, mucosal ulceration, or oral-intake dehydration risk.",
    },
    prostate: {
      key: "prostate",
      focusTitle: "Pelvis, Bladder & Retroperitoneum",
      zoneLabel: "Pelvic Basin · Bladder, Pelvis & Kidneys",
      aliases: ["prostate", "pelvic", "ovarian", "cervical", "uterine", "endometrial", "bladder", "testicular", "renal", "kidney"],
      target_organ_mesh: ["bladder", "pelvis", "kidney_l", "kidney_r"],
      camera_preset: { pos: [0.0, 0.08, 1.38], target: [0.0, 0.08, 0.02], xray_opacity: 62 },
      patient_explanation:
        "Your pelvic organs and lower back support healthy bladder flow and core balance. Mild pressure, urinary frequency, or pelvic ache can arise during therapy—tap any tender spot to keep your care team updated.",
      clinician_explanation:
        "Pelvic basin, urinary bladder, and bilateral renal structures; assess pins for radiation cystitis, outlet/ureteral irritation, pelvic osseous discomfort, or renal toxicity (SCr/CrCl).",
    },
    head_neck: {
      key: "head_neck",
      focusTitle: "Head, Oral Cavity & Neck",
      zoneLabel: "Craniofacial & Cervical Neck Region",
      aliases: ["head_neck", "head & neck", "head and neck", "oral", "throat", "thyroid", "larynx", "pharynx", "tongue"],
      target_organ_mesh: ["skull", "mandible", "trachea", "carotid_l", "carotid_r"],
      camera_preset: { pos: [0.0, 0.78, 1.05], target: [0.0, 0.76, 0.02], xray_opacity: 52 },
      patient_explanation:
        "This region includes your mouth, jaw, throat, and neck nodes involved in speaking and comfortable swallowing. Mouth sores, dry mouth, or throat soreness can happen during treatment—pin here early if swallowing becomes painful.",
      clinician_explanation:
        "Oropharyngeal, mandibular, and cervical lymphatic zones; monitor for Grade 2–3 oral mucositis, dysphagia, salivary dysfunction, and deep cervical nodal tenderness.",
    },
    brain: {
      key: "brain",
      focusTitle: "Brain & Central Nervous System",
      zoneLabel: "Cranial Vault · Brain & Meninges",
      aliases: ["brain", "cns", "glioma", "glioblastoma", "neuro", "meningioma", "astrocytoma"],
      target_organ_mesh: ["brain", "skull"],
      camera_preset: { pos: [0.0, 0.84, 0.98], target: [0.0, 0.84, 0.01], xray_opacity: 55 },
      patient_explanation:
        "Your brain rests protected inside the skull and coordinates movement, balance, and sensation. Track headaches, dizziness, or tingling by pinning where discomfort starts—or tap Full Body to mark arm/leg tingling.",
      clinician_explanation:
        "Intracranial CNS vault; correlate cranial pins and peripheral paresthesias with peritumoral edema, steroid taper effects, or focal neurological red flags.",
    },
    leukemia: {
      key: "leukemia",
      focusTitle: "Marrow, Spleen & Lymphatic System",
      zoneLabel: "Systemic Hematologic · Spine Marrow, Spleen & Thoracic Nodes",
      aliases: ["leukemia", "lymphoma", "myeloma", "blood", "hematologic", "hodgkin", "aml", "cml", "cll", "all"],
      target_organ_mesh: ["spleen", "spine_lumbar", "spine_thoracic", "pelvis", "veins_thorax"],
      camera_preset: { pos: [0.0, 0.06, 2.85], target: [0.0, 0.04, 0.0], xray_opacity: 55 },
      patient_explanation:
        "Blood and lymphatic cancers move through marrow, spleen, and lymph vessels across your body rather than one single spot. Watch for fevers, bone aches, or new neck/underarm swelling, and tap Full Body anytime to mark anywhere.",
      clinician_explanation:
        "Systemic hematologic profile highlighting axial marrow (spine/pelvis), spleen, and central venous drainage; prioritize Nadir febrile neutropenia surveillance, bone pain, splenomegaly, and bleeding.",
    },
    general: {
      key: "general",
      focusTitle: "Full-Body Oncology Care Overview",
      zoneLabel: "Whole-Body Anatomical Baseline",
      aliases: [],
      target_organ_mesh: ["heart", "lung_l", "lung_r", "liver", "stomach", "chemo_port_assembly"],
      camera_preset: { pos: [0.0, 0.05, 3.2], target: [0.0, 0.0, 0.0], xray_opacity: 0 },
      patient_explanation:
        "Rotate, zoom, or slide the Anatomical Layer to explore chest, abdomen, and spine structures. Tap any spot where you feel pain, numbness, or warmth to receive calm day-to-day guidance.",
      clinician_explanation:
        "Full-body baseline with chest port reference and visceral overlay; review localized 3D pain pins alongside vitals trends and CTCAE grade correlations.",
    },
  };

  function resolveCancerAnatomy(cancerType) {
    const raw = String(cancerType || "").trim().toLowerCase();
    if (!raw) return CANCER_ANATOMY_MAP.general;
    for (const entry of Object.values(CANCER_ANATOMY_MAP)) {
      if (entry.key === "general") continue;
      if (entry.aliases.some((kw) => raw.includes(kw))) {
        return entry;
      }
    }
    return CANCER_ANATOMY_MAP.general;
  }

  const SENSATIONS = [
    ["sharp", "Sharp"],
    ["dull_ache", "Dull Ache"],
    ["burning", "Burning"],
    ["tingling_numb", "Tingling / Numb"],
    ["swelling_hot", "Swelling / Hot"],
  ];

  const DURATIONS = [
    ["just_started", "Just started"],
    ["few_days", "Few days"],
    ["getting_worse", "Getting worse"],
  ];

  const activeInstances = new WeakMap();
  const viewStateCache = new Map();
  const pendingFocusByCircle = new Map();

  function formatSubsiteName(subsite) {
    if (!subsite) return "";
    return SUBSITE_LABELS[subsite] || String(subsite).replace(/_/g, " ").replace(/\b\w/g, (m) => m.toUpperCase());
  }

  function resolveEffectiveLocalization(cancerType, localization) {
    if (localization && localization.target_organ && ORGAN_GROUP_TITLES[localization.target_organ]) {
      return {
        target_organ: localization.target_organ,
        cancer_subsite: localization.cancer_subsite || null,
        lesion_summary: localization.lesion_summary || null,
        source_report_title: localization.source_report_title || null,
      };
    }
    const focus = resolveCancerAnatomy(cancerType);
    const fallbackOrgan = FOCUS_KEY_TO_ATLAS[focus.key] || null;
    if (!fallbackOrgan) return null;
    return {
      target_organ: fallbackOrgan,
      cancer_subsite: null,
      lesion_summary: null,
      source_report_title: cancerType || focus.focusTitle,
    };
  }

  function requestOrganFocus(circleId, localization) {
    if (!circleId || !localization) return;
    pendingFocusByCircle.set(String(circleId), localization);
  }

  function esc(val) {
    return ns.api.escapeHtml(val ?? "");
  }

  function hasWebGL() {
    try {
      const c = document.createElement("canvas");
      return Boolean(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")));
    } catch (_) {
      return false;
    }
  }

  function triageColorHex(level) {
    if (level === "red") return 0xdc2626;
    if (level === "amber") return 0xd97706;
    return 0x0d9488;
  }

  // Deterministic anatomical classifier calibrated to normalized height [-1.00, +1.00], facing +Z.
  function mapSurfacePointToZone(point, worldNormal) {
    const x = point.x;
    const y = point.y;
    const z = point.z;
    const nz = worldNormal ? worldNormal.z : z >= 0 ? 0.6 : -0.6;
    const absX = Math.abs(x);

    // 1. Hands & fingers (A-pose wrists/palms/fingers span |x| >= 0.245 around mid-thigh level)
    if (absX >= 0.245 && y >= -0.22 && y <= 0.12) {
      return ZONE_BY_ID[x >= 0 ? "hand_left_distal" : "hand_right_distal"];
    }

    // 2. Arms, elbows, deltoids
    if (y >= 0.02 && y < 0.69 && absX > 0.205) {
      return ZONE_BY_ID[x >= 0 ? "arm_left" : "arm_right"];
    }

    // 3. Head & neck
    if (y >= 0.69) {
      return ZONE_BY_ID.head_neck;
    }

    // 4. Posterior torso / back / lumbar spine
    if (y >= 0.04 && y < 0.65 && absX <= 0.205 && (nz < -0.35 || z < -0.05)) {
      return ZONE_BY_ID.lumbar_spine;
    }

    // 5. Anterior / lateral chest & port sites
    if (y >= 0.42 && y < 0.69) {
      if (absX <= 0.055) return ZONE_BY_ID.chest_central;
      return ZONE_BY_ID[x > 0 ? "chest_port_left" : "chest_port_right"];
    }

    // 6. Upper abdomen (RUQ liver vs LUQ stomach)
    if (y >= 0.22 && y < 0.42) {
      return ZONE_BY_ID[x <= 0 ? "ruq_abdomen" : "luq_abdomen"];
    }

    // 7. Lower abdomen / pelvis
    if (y >= -0.02 && y < 0.22) {
      return ZONE_BY_ID.pelvis_lower_abdomen;
    }

    // 8. Lower extremities: thighs, calves, feet
    if (y >= -0.46) {
      return ZONE_BY_ID[x >= 0 ? "thigh_left" : "thigh_right"];
    }
    if (y >= -0.86) {
      return ZONE_BY_ID[x >= 0 ? "calf_left" : "calf_right"];
    }
    return ZONE_BY_ID[x >= 0 ? "foot_left_distal" : "foot_right_distal"];
  }

  function inferFallbackNormal(T, pos, meshZone) {
    if (meshZone === "lumbar_spine" || pos.z < -0.03) return new T.Vector3(0, 0.08, -1).normalize();
    if (meshZone === "foot_left_distal" || meshZone === "foot_right_distal") return new T.Vector3(0, 0.72, 0.69).normalize();
    if (meshZone === "arm_left" || meshZone === "hand_left_distal") return new T.Vector3(0.45, 0.1, 0.88).normalize();
    if (meshZone === "arm_right" || meshZone === "hand_right_distal") return new T.Vector3(-0.45, 0.1, 0.88).normalize();
    return new T.Vector3(pos.x * 0.4, 0.06, pos.z >= 0 ? 0.95 : -0.95).normalize();
  }

  function buildSurfacePinGroup(T, { colorHex, point, normal, isPreview }) {
    const group = new T.Group();
    const up = new T.Vector3(0, 1, 0);
    const nrm = normal.clone().normalize();
    const quat = new T.Quaternion().setFromUnitVectors(up, nrm);

    const ringGeo = new T.TorusGeometry(isPreview ? 0.024 : 0.021, 0.0038, 10, 28);
    ringGeo.rotateX(Math.PI / 2);
    const ringMat = new T.MeshStandardMaterial({
      color: colorHex,
      emissive: colorHex,
      emissiveIntensity: isPreview ? 0.95 : 0.75,
      roughness: 0.28,
    });
    const ring = new T.Mesh(ringGeo, ringMat);
    ring.position.copy(point).addScaledVector(nrm, 0.004);
    ring.quaternion.copy(quat);
    ring.renderOrder = 20;
    group.add(ring);

    const stemGeo = new T.CylinderGeometry(0.0042, 0.0022, 0.024, 12);
    const stemMat = new T.MeshStandardMaterial({
      color: colorHex,
      emissive: colorHex,
      emissiveIntensity: 0.42,
      roughness: 0.35,
    });
    const stem = new T.Mesh(stemGeo, stemMat);
    stem.position.copy(point).addScaledVector(nrm, 0.015);
    stem.quaternion.copy(quat);
    stem.renderOrder = 20;
    group.add(stem);

    const headGeo = new T.SphereGeometry(isPreview ? 0.018 : 0.022, 18, 16);
    const headMat = new T.MeshStandardMaterial({
      color: colorHex,
      emissive: colorHex,
      emissiveIntensity: isPreview ? 0.9 : 0.78,
      roughness: 0.22,
      metalness: 0.1,
    });
    const head = new T.Mesh(headGeo, headMat);
    head.position.copy(point).addScaledVector(nrm, 0.03);
    head.renderOrder = 21;
    group.add(head);

    return group;
  }

  // Subcutaneous Left Chest Port + Tunneled Venous Catheter into Superior Vena Cava
  function buildChemoPortAssembly(T) {
    const portGroup = new T.Group();
    portGroup.name = "chemo_port_assembly";

    const titaniumMat = new T.MeshPhysicalMaterial({
      color: 0x94a3b8,
      metalness: 0.62,
      roughness: 0.26,
      clearcoat: 0.4,
      transparent: true,
      opacity: 0,
    });
    const septumMat = new T.MeshPhysicalMaterial({
      color: 0x0ea5e9,
      emissive: 0x0284c7,
      emissiveIntensity: 0.45,
      roughness: 0.25,
      clearcoat: 0.5,
      transparent: true,
      opacity: 0,
    });
    const catheterMat = new T.MeshPhysicalMaterial({
      color: 0x38bdf8,
      emissive: 0x0369a1,
      emissiveIntensity: 0.35,
      roughness: 0.3,
      transparent: true,
      opacity: 0,
    });

    // Port base & silicone septum nestled just inferior to left clavicle (+0.092, +0.56, +0.098)
    const portPos = new T.Vector3(0.092, 0.56, 0.098);
    const portNormal = new T.Vector3(0.22, 0.15, 0.96).normalize();
    const quat = new T.Quaternion().setFromUnitVectors(new T.Vector3(0, 1, 0), portNormal);

    const housing = new T.Mesh(new T.CylinderGeometry(0.022, 0.025, 0.012, 24), titaniumMat);
    housing.position.copy(portPos);
    housing.quaternion.copy(quat);
    housing.renderOrder = 5;
    portGroup.add(housing);

    const septum = new T.Mesh(new T.CylinderGeometry(0.014, 0.014, 0.004, 24), septumMat);
    septum.position.copy(portPos).addScaledVector(portNormal, 0.006);
    septum.quaternion.copy(quat);
    septum.renderOrder = 5;
    portGroup.add(septum);

    // Subcutaneous catheter curving over left subclavian vein into Superior Vena Cava
    const curve = new T.CatmullRomCurve3([
      new T.Vector3(0.088, 0.57, 0.094),
      new T.Vector3(0.072, 0.628, 0.062),
      new T.Vector3(0.032, 0.635, 0.028),
      new T.Vector3(-0.012, 0.612, 0.016),
      new T.Vector3(-0.014, 0.532, 0.022),
    ]);
    const catheter = new T.Mesh(new T.TubeGeometry(curve, 36, 0.0042, 10, false), catheterMat);
    catheter.renderOrder = 5;
    portGroup.add(catheter);

    return { portGroup, materials: [titaniumMat, septumMat, catheterMat] };
  }

  function createSystemMaterial(T, systemName, nodeName) {
    if (systemName === "skeleton") {
      return new T.MeshPhysicalMaterial({
        color: 0xf1ede4,
        roughness: 0.58,
        metalness: 0.02,
        clearcoat: 0.06,
        transparent: true,
        opacity: 0,
      });
    }
    if (systemName === "vessels") {
      const isArtery = nodeName.includes("aorta") || nodeName.includes("arteries") || nodeName.includes("carotid");
      return new T.MeshPhysicalMaterial({
        color: isArtery ? 0xdc2626 : 0x2563eb,
        roughness: 0.34,
        metalness: 0.04,
        clearcoat: 0.25,
        transparent: true,
        opacity: 0,
      });
    }
    // Organs: clean medical color coding
    let col = 0xc98a82;
    let rough = 0.42;
    if (nodeName === "heart") {
      col = 0xc9424f;
      rough = 0.34;
    } else if (nodeName.startsWith("lung") || nodeName === "trachea" || nodeName === "bronchi") {
      col = 0xd99294;
      rough = 0.46;
    } else if (nodeName === "liver") {
      col = 0x9b453e;
      rough = 0.36;
    } else if (nodeName === "stomach" || nodeName === "esophagus" || nodeName === "colon" || nodeName === "small_intestine") {
      col = 0xd48e6c;
      rough = 0.44;
    } else if (nodeName.startsWith("kidney") || nodeName === "spleen") {
      col = 0xa85258;
      rough = 0.38;
    } else if (nodeName === "brain") {
      col = 0xe2b6ae;
      rough = 0.5;
    }
    return new T.MeshPhysicalMaterial({
      color: col,
      roughness: rough,
      metalness: 0.02,
      clearcoat: 0.16,
      transparent: true,
      opacity: 0,
    });
  }

  function disposeGroupChildren(grp) {
    while (grp.children.length > 0) {
      const ch = grp.children[0];
      ch.traverse((node) => {
        if (node.geometry) node.geometry.dispose();
        if (node.material) node.material.dispose();
      });
      grp.remove(ch);
    }
  }

  function mount(container, opts) {
    if (!container) return;
    const prev = activeInstances.get(container);
    if (prev && prev.cleanup) prev.cleanup();

    const {
      circleId,
      mode = "patient", // "patient" | "clinician"
      cancerType = null,
      cancerLocalization = null,
      pins = [],
      onPinsChanged = null,
    } = opts || {};

    const consumedPending = pendingFocusByCircle.get(String(circleId || ""));
    if (consumedPending) pendingFocusByCircle.delete(String(circleId || ""));
    const effectiveLoc = resolveEffectiveLocalization(cancerType, consumedPending || cancerLocalization);

    const cancerFocus = resolveCancerAnatomy(cancerType);
    const hasPrimaryFocus = cancerFocus.key !== "general" || Boolean(effectiveLoc);
    const locSig = effectiveLoc ? `${effectiveLoc.target_organ}:${effectiveLoc.cancer_subsite || ""}:${effectiveLoc.source_report_title || ""}` : "none";
    const viewKey = `${circleId || "default"}:${mode}:${cancerFocus.key}:${locSig}`;
    const cachedView = consumedPending ? null : viewStateCache.get(viewKey);
    let organOnlyMode =
      consumedPending
        ? Boolean(effectiveLoc)
        : cachedView && typeof cachedView.organOnlyMode === "boolean"
        ? cachedView.organOnlyMode
        : Boolean(effectiveLoc && effectiveLoc.cancer_subsite);
    let activePreset = (cachedView && cachedView.snap) || (organOnlyMode || hasPrimaryFocus ? "primary" : "front");
    let layerPct =
      cachedView && typeof cachedView.layerPct === "number"
        ? cachedView.layerPct
        : cancerFocus.camera_preset.xray_opacity;

    let selectedZone = null;
    let selectedCoords = { x: 0, y: 0, z: 0 };
    let selectedNormal = null;
    let selectedSensation = "tingling_numb";
    let selectedDuration = "few_days";
    let selectedCycleFilter = "all";
    let use2dFallback = !hasWebGL();

    const cyclesAvailable = Array.from(
      new Set(pins.map((p) => p.cycle_number).filter((n) => typeof n === "number"))
    ).sort((a, b) => a - b);

    function visiblePins() {
      if (selectedCycleFilter === "all") return pins;
      const target = parseInt(selectedCycleFilter, 10);
      return pins.filter((p) => p.cycle_number === target);
    }

    function layerBadgeLabel(pct) {
      if (pct <= 5) return `${pct}% · Skin Only`;
      if (pct >= 80) return `${pct}% · Deep Internal`;
      return `${pct}% · X-Ray`;
    }

    container.innerHTML = `
      <div class="bm3d-shell">
        <div class="bm3d-stage-wrap">
          <div class="bm3d-toolbar">
            <div style="display:flex;gap:4px;flex-wrap:wrap;">
              ${
                hasPrimaryFocus
                  ? `<button type="button" class="quick-pill bm3d-snap ${activePreset === "primary" ? "active" : ""}" data-snap="primary" title="Focus ${esc(cancerFocus.focusTitle)}">Primary Site</button>`
                  : ""
              }
              <button type="button" class="quick-pill bm3d-snap ${activePreset === "front" ? "active" : ""}" data-snap="front">Full Body</button>
              <button type="button" class="quick-pill bm3d-snap ${activePreset === "back" ? "active" : ""}" data-snap="back">Back</button>
              <button type="button" class="quick-pill bm3d-snap ${activePreset === "hands" ? "active" : ""}" data-snap="hands">Hands/Feet</button>
              <button type="button" class="quick-pill bm3d-snap ${activePreset === "chest" ? "active" : ""}" data-snap="chest">Port/Chest</button>
            </div>
            <div style="display:flex;gap:4px;align-items:center;">
              <button type="button" class="btn btn-secondary bm3d-zoom" data-dir="in" style="min-height:26px;padding:2px 9px;font-size:0.78rem;" title="Zoom In">+</button>
              <button type="button" class="btn btn-secondary bm3d-zoom" data-dir="out" style="min-height:26px;padding:2px 9px;font-size:0.78rem;" title="Zoom Out">-</button>
              <button type="button" class="btn btn-secondary bm3d-toggle-2d" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">${use2dFallback ? "3D View" : "2D Tap"}</button>
            </div>
          </div>

          <div class="bm3d-layer-bar">
            <span class="bm3d-layer-title">Anatomical Layer</span>
            <input type="range" id="bm3d-layer-slider" class="bm3d-layer-slider" min="0" max="100" value="${layerPct}" aria-label="Anatomical Layer X-Ray Depth" />
            <span class="bm3d-layer-readout" id="bm3d-layer-readout">${layerBadgeLabel(layerPct)}</span>
            <div style="display:flex;gap:3px;flex-wrap:wrap;">
              <button type="button" class="quick-pill bm3d-layer-quick" data-layer="0" style="font-size:0.68rem;padding:2px 6px;">Skin</button>
              <button type="button" class="quick-pill bm3d-layer-quick" data-layer="55" style="font-size:0.68rem;padding:2px 6px;">X-Ray</button>
              <button type="button" class="quick-pill bm3d-layer-quick" data-layer="100" style="font-size:0.68rem;padding:2px 6px;">Deep</button>
              <button type="button" id="bm3d-organ-only-btn" class="quick-pill bm3d-organ-only ${organOnlyMode ? "active" : ""}" ${effectiveLoc ? "" : "disabled"} style="font-size:0.68rem;padding:2px 7px;" title="${effectiveLoc ? `Isolate ${esc(ORGAN_GROUP_TITLES[effectiveLoc.target_organ] || effectiveLoc.target_organ)}` : "Organ isolation disabled — cancer type is unmapped, using translucent X-Ray"}">Organ Only</button>
            </div>
            ${!effectiveLoc ? `<span class="ux-disabled-hint">Organ Only unavailable (unmapped diagnosis) — X-Ray active</span>` : ""}
          </div>

          <div id="bm3d-organ-callout-${circleId}-${mode}" class="bm3d-organ-callout hidden"></div>
          <div class="bm3d-canvas-host" id="bm3d-host-${circleId}-${mode}"></div>

          <div class="bm3d-credit-bar">
            <span>Sculpted 3D Anatomy · Segmented Multi-Organ Oncology Atlas</span>
            <span style="opacity:0.75;">BodyParts3D &amp; OncoCircle Atlas (CC BY 4.0)</span>
          </div>

          ${
            mode === "clinician" && cyclesAvailable.length > 0
              ? `<div class="bm3d-timeline-bar">
                  <span style="font-size:0.74rem;font-weight:700;">Cycle Scrub:</span>
                  <button type="button" class="quick-pill bm3d-cyc-flt ${selectedCycleFilter === "all" ? "active" : ""}" data-cyc="all">All (${pins.length})</button>
                  ${cyclesAvailable
                    .map(
                      (cnum) =>
                        `<button type="button" class="quick-pill bm3d-cyc-flt ${selectedCycleFilter === String(cnum) ? "active" : ""}" data-cyc="${cnum}">Cycle ${cnum}</button>`
                    )
                    .join("")}
                </div>`
              : ""
          }
        </div>

        <div class="bm3d-side">
          ${
            mode === "patient"
              ? `
            <div class="bm3d-sheet" id="bm3d-sheet">
              <div style="font-size:0.84rem;font-weight:700;color:var(--text-primary);" id="bm3d-picked-label">
                Tap any zone on the 3D body to drop a symptom pin
              </div>
              <div class="bm3d-form hidden" id="bm3d-form-fields">
                <label class="slider-row"><span>Intensity</span><input id="bm3d-sev" type="range" min="1" max="10" value="5" /><strong id="bm3d-sev-v">5</strong></label>
                <div style="font-size:0.74rem;font-weight:700;color:var(--text-muted);">Sensation</div>
                <div class="flag-chips" id="bm3d-sens-chips">
                  ${SENSATIONS.map(([k, lbl]) => `<button type="button" class="flag-chip ${k === selectedSensation ? "selected" : ""}" data-sens="${k}">${lbl}</button>`).join("")}
                </div>
                <div style="font-size:0.74rem;font-weight:700;color:var(--text-muted);">Onset / Duration</div>
                <div class="flag-chips" id="bm3d-dur-chips">
                  ${DURATIONS.map(([k, lbl]) => `<button type="button" class="flag-chip ${k === selectedDuration ? "selected" : ""}" data-dur="${k}">${lbl}</button>`).join("")}
                </div>
                <input id="bm3d-note" class="input" maxlength="300" data-char-limit="1" placeholder="Optional note (e.g. worse when touching cold items)" />
                <button type="button" id="bm3d-save-btn" class="btn btn-primary btn-full">Save 3D Symptom Pin</button>
              </div>
            </div>`
              : `<div style="font-size:0.82rem;font-weight:700;">Clinician Anatomical Breakdown &amp; Dual Notes</div>`
          }

          <div class="bm3d-focus-card" id="bm3d-focus-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
              <strong style="font-size:0.79rem;color:var(--text-primary);">Care Focus: ${esc(
                effectiveLoc && ORGAN_GROUP_TITLES[effectiveLoc.target_organ]
                  ? ORGAN_GROUP_TITLES[effectiveLoc.target_organ]
                  : cancerFocus.focusTitle
              )}</strong>
              <span class="badge-pill" style="font-size:0.68rem;">${esc(
                effectiveLoc && effectiveLoc.cancer_subsite
                  ? formatSubsiteName(effectiveLoc.cancer_subsite)
                  : cancerType || cancerFocus.zoneLabel
              )}</span>
            </div>
            ${
              effectiveLoc && effectiveLoc.lesion_summary
                ? `<div style="font-size:0.74rem;font-weight:700;color:#be123c;background:#fff1f2;border:1px solid #fecdd3;border-radius:8px;padding:4px 8px;">
                     Highlighted Site: ${esc(formatSubsiteName(effectiveLoc.cancer_subsite) || ORGAN_GROUP_TITLES[effectiveLoc.target_organ])} — ${esc(effectiveLoc.lesion_summary)}${effectiveLoc.source_report_title ? ` (${esc(effectiveLoc.source_report_title)})` : ""}
                   </div>`
                : ""
            }
            <div style="font-size:0.75rem;color:var(--text-secondary);line-height:1.45;">
              ${esc(mode === "clinician" ? cancerFocus.clinician_explanation : cancerFocus.patient_explanation)}
            </div>
            ${
              mode === "patient"
                ? `<div style="font-size:0.68rem;color:var(--text-muted);">Educational guide — not a diagnosis. Tap Full Body anytime to pin symptoms anywhere.</div>`
                : `<div style="font-size:0.68rem;color:var(--text-muted);">Atlas Group: ${esc(effectiveLoc ? effectiveLoc.target_organ : "general")}${effectiveLoc?.cancer_subsite ? ` · Sub-Mesh: ${esc(effectiveLoc.cancer_subsite)}` : ""}</div>`
            }
          </div>

          <div class="bm3d-pins-list" id="bm3d-pins-list"></div>
        </div>
      </div>
    `;

    const host = container.querySelector(".bm3d-canvas-host");
    let animId = null;
    let renderer = null;
    let scene = null;
    let camera = null;
    let controls = null;
    let bodyMeshes = [];
    let skinGroups = [];
    let skinMaterial = null;
    let internalNodes = [];
    let internalMaterials = [];
    let atlasRoot = null;
    let atlasGroups = new Map();
    let atlasLoaded = false;
    let activeOrganMeshes = [];
    let subsitePulseEntries = [];
    let focalLesionMesh = null;
    let shadowDiscMesh = null;
    let targetPulseEntries = [];
    let pinGroup = null;
    let previewPinGroup = null;
    let resizeObs = null;
    let camGoal = null;
    let disposed = false;

    function saveCameraState() {
      if (!camera || !controls) return;
      viewStateCache.set(viewKey, {
        pos: [camera.position.x, camera.position.y, camera.position.z],
        target: [controls.target.x, controls.target.y, controls.target.z],
        snap: activePreset,
        layerPct,
        organOnlyMode,
      });
    }

    function updateOrganCalloutOverlay() {
      const callout = container.querySelector(".bm3d-organ-callout");
      if (!callout) return;
      const canIsolate = Boolean(organOnlyMode && effectiveLoc && atlasGroups.has(effectiveLoc.target_organ));
      if (!canIsolate) {
        callout.classList.add("hidden");
        return;
      }
      const organTitle = ORGAN_GROUP_TITLES[effectiveLoc.target_organ] || effectiveLoc.target_organ;
      const subTitle = effectiveLoc.cancer_subsite ? formatSubsiteName(effectiveLoc.cancer_subsite) : organTitle;
      const summary = effectiveLoc.lesion_summary ? ` — ${effectiveLoc.lesion_summary}` : "";
      const src = effectiveLoc.source_report_title ? ` (${effectiveLoc.source_report_title})` : "";
      callout.textContent = `Highlighted: ${subTitle}${summary}${src}`;
      callout.classList.remove("hidden");
    }

    function frameIsolatedOrgan(organKey) {
      if (!camera || !controls || !window.OncoThree) return;
      const grp = atlasGroups.get(organKey);
      if (!grp) return;
      const T = window.OncoThree;
      grp.updateMatrixWorld(true);
      const box = new T.Box3().setFromObject(grp);
      if (box.isEmpty()) return;
      const c = new T.Vector3();
      const sz = new T.Vector3();
      box.getCenter(c);
      box.getSize(sz);
      const radius = Math.max(0.11, sz.length() * 0.5);
      const dist = Math.max(0.46, Math.min(2.4, radius * 3.1));
      const offset = new T.Vector3(0.06, 0.12, 1.0).normalize().multiplyScalar(dist);
      camGoal = { pos: c.clone().add(offset), target: c };
    }

    function applyOrganIsolationState(shouldFrame = false) {
      const canIsolate = Boolean(organOnlyMode && effectiveLoc && atlasGroups.has(effectiveLoc.target_organ));
      const organBtn = container.querySelector("#bm3d-organ-only-btn");
      if (organBtn) {
        organBtn.classList.toggle("active", canIsolate);
      }

      if (canIsolate) {
        skinGroups.forEach((sg) => (sg.visible = false));
        bodyMeshes.forEach((m) => (m.visible = false));
        internalNodes.forEach((n) => (n.visible = false));
        if (shadowDiscMesh) shadowDiscMesh.visible = false;

        if (atlasRoot) atlasRoot.visible = true;
        atlasGroups.forEach((grp, key) => {
          grp.visible = key === effectiveLoc.target_organ;
        });
        if (focalLesionMesh) focalLesionMesh.visible = true;
        if (shouldFrame) frameIsolatedOrgan(effectiveLoc.target_organ);
        const readout = container.querySelector("#bm3d-layer-readout");
        if (readout) readout.textContent = `Organ Only · ${ORGAN_GROUP_TITLES[effectiveLoc.target_organ] || effectiveLoc.target_organ}`;
        updateOrganCalloutOverlay();
        saveCameraState();
        return true;
      }

      // Restore body skin & base anatomical layers
      if (organOnlyMode && (!effectiveLoc || (atlasLoaded && !atlasGroups.has(effectiveLoc.target_organ)))) {
        // Safe fallback when cancer type is unmapped
        organOnlyMode = false;
        if (organBtn) organBtn.classList.remove("active");
      }
      if (atlasRoot) atlasRoot.visible = false;
      if (focalLesionMesh) focalLesionMesh.visible = false;
      skinGroups.forEach((sg) => (sg.visible = true));
      bodyMeshes.forEach((m) => (m.visible = true));
      if (shadowDiscMesh) shadowDiscMesh.visible = true;
      updateOrganCalloutOverlay();
      return false;
    }

    function applyLayerDepth(pct, optsDepth) {
      const keepOrgan = Boolean(optsDepth && optsDepth.keepOrganOnly);
      if (!keepOrgan && organOnlyMode) {
        organOnlyMode = false;
      }
      layerPct = Math.max(0, Math.min(100, Number(pct) || 0));
      const isolatedNow = applyOrganIsolationState(false);
      const readout = container.querySelector("#bm3d-layer-readout");
      if (readout && !isolatedNow) readout.textContent = layerBadgeLabel(layerPct);
      const slider = container.querySelector("#bm3d-layer-slider");
      if (slider && Number(slider.value) !== layerPct) slider.value = String(layerPct);
      container.querySelectorAll(".bm3d-layer-quick").forEach((b) => {
        b.classList.toggle("active", !isolatedNow && Number(b.dataset.layer) === layerPct);
      });
      if (isolatedNow) return;

      const t = layerPct / 100;
      if (skinMaterial) {
        const nextTransp = layerPct > 0;
        const transpChanged = skinMaterial.transparent !== nextTransp;
        if (layerPct === 0) {
          skinMaterial.transparent = false;
          skinMaterial.opacity = 1.0;
          skinMaterial.depthWrite = true;
        } else {
          skinMaterial.transparent = true;
          skinMaterial.opacity = Number((1.0 - 0.88 * t).toFixed(3));
          skinMaterial.depthWrite = false;
        }
        if (transpChanged) skinMaterial.needsUpdate = true;
      }

      const showInternal = layerPct > 0;
      const internalAlpha = showInternal ? Math.min(1.0, t * 2.2) : 0;
      const solidInternal = internalAlpha >= 0.85;
      internalNodes.forEach((n) => {
        n.visible = showInternal;
      });
      internalMaterials.forEach((m) => {
        const nextTransp = !solidInternal;
        const changed = m.transparent !== nextTransp;
        m.transparent = nextTransp;
        m.opacity = internalAlpha;
        m.depthWrite = true;
        if (changed) m.needsUpdate = true;
      });
      saveCameraState();
    }

    function syncPreviewPin() {
      if (!previewPinGroup || !window.OncoThree) return;
      disposeGroupChildren(previewPinGroup);
      if (!selectedZone) return;
      const T = window.OncoThree;
      const pt = new T.Vector3(selectedCoords.x, selectedCoords.y, selectedCoords.z);
      const nrm = selectedNormal
        ? new T.Vector3(selectedNormal.x, selectedNormal.y, selectedNormal.z)
        : inferFallbackNormal(T, pt, selectedZone.zone);
      previewPinGroup.add(buildSurfacePinGroup(T, { colorHex: 0x0284c7, point: pt, normal: nrm, isPreview: true }));
    }

    function selectZone(zoneObj, coords, normalObj) {
      selectedZone = zoneObj;
      selectedCoords = coords || { x: zoneObj.pos[0], y: zoneObj.pos[1], z: zoneObj.pos[2] };
      selectedNormal = normalObj || null;
      syncPreviewPin();
      host.querySelectorAll(".bm2d-zone").forEach((el) => {
        el.classList.toggle("selected", el.dataset.zone === zoneObj.zone);
      });
      const lbl = container.querySelector("#bm3d-picked-label");
      const formFields = container.querySelector("#bm3d-form-fields");
      if (lbl) lbl.textContent = `Pinned: ${zoneObj.label}`;
      if (formFields) {
        const wasHidden = formFields.classList.contains("hidden");
        formFields.classList.remove("hidden");
        if (wasHidden) {
          formFields.classList.remove("craft-sheet-spring");
          void formFields.offsetWidth;
          formFields.classList.add("craft-sheet-spring");
        }
      }
    }

    function renderPinsList() {
      const box = container.querySelector("#bm3d-pins-list");
      if (!box) return;
      const list = visiblePins();
      if (!list.length) {
        box.innerHTML = `<div class="ux-empty-teach"><strong>No anatomical pins recorded yet</strong><span>Rotate or tap any region on the 3D body to drop a pin — OncoCircle generates calm guidance for you and clinical notes for your oncologist.</span></div>`;
        return;
      }
      box.innerHTML = list
        .slice(0, 12)
        .map((p) => {
          const badgeCls = p.triage_level === "red" ? "red" : p.triage_level === "amber" ? "amber" : "green";
          const copy = mode === "clinician" ? p.clinician_clinical_note : p.patient_summary;
          return `
            <div class="bm3d-pin-card ${esc(badgeCls)}" data-pin-id="${esc(p.id)}" style="cursor:pointer;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                <strong style="font-size:0.82rem;">${esc(p.mesh_label)} (${p.severity}/10)</strong>
                <div style="display:flex;gap:5px;align-items:center;">
                  <span class="triage-badge ${esc(badgeCls)}">${esc(p.triage_level.toUpperCase())} · G${p.ctcae_grade}</span>
                  ${p.cycle_number ? `<span class="badge-pill">C${p.cycle_number} D${p.cycle_day || 1}</span>` : ""}
                  ${mode === "patient" ? `<button type="button" class="icon-btn bm3d-del-pin" data-id="${esc(p.id)}" title="Remove pin" style="width:24px;height:24px;font-size:0.75rem;">✕</button>` : ""}
                </div>
              </div>
              <div style="font-size:0.78rem;color:var(--text-secondary);line-height:1.45;">${esc(copy)}</div>
              ${
                mode === "clinician" && p.coordinates
                  ? `<div style="font-size:0.7rem;color:var(--text-muted);">Mesh: ${esc(p.mesh_zone)} · xyz(${p.coordinates.x}, ${p.coordinates.y}, ${p.coordinates.z})</div>`
                  : ""
              }
            </div>`;
        })
        .join("");

      box.querySelectorAll(".bm3d-pin-card").forEach((card) => {
        card.addEventListener("click", (e) => {
          if (e.target.closest(".bm3d-del-pin") || !window.OncoThree || !camera || !controls) return;
          const pin = pins.find((x) => x.id === card.dataset.pinId);
          if (!pin || !pin.coordinates) return;
          const T = window.OncoThree;
          const targetPt = new T.Vector3(pin.coordinates.x || 0, pin.coordinates.y || 0, pin.coordinates.z || 0);
          const sideZ = targetPt.z < -0.02 || pin.mesh_zone === "lumbar_spine" ? -1.45 : 1.45;
          camGoal = {
            target: targetPt.clone(),
            pos: new T.Vector3(targetPt.x * 0.6, targetPt.y + 0.08, sideZ),
          };
        });
      });

      box.querySelectorAll(".bm3d-del-pin").forEach((btn) => {
        const doDelete = async () => {
          try {
            await ns.api.del(`/api/pain-pins/${btn.dataset.id}`);
            const idx = pins.findIndex((x) => x.id === btn.dataset.id);
            if (idx >= 0) pins.splice(idx, 1);
            renderPinsList();
            sync3dPinMarkers();
            if (onPinsChanged) onPinsChanged(pins);
          } catch (err) {
            ns.notify.toast(err.message, "error");
          }
        };
        if (ns.craft?.bindHoldConfirm) {
          ns.craft.bindHoldConfirm(btn, {
            durationMs: 750,
            hintText: "Hold briefly to delete symptom pin",
            onConfirm: doDelete,
          });
        } else {
          btn.addEventListener("click", doDelete);
        }
      });
    }

    function sync3dPinMarkers() {
      if (!pinGroup || !window.OncoThree) return;
      disposeGroupChildren(pinGroup);
      const T = window.OncoThree;
      visiblePins().forEach((p) => {
        const zInfo = ZONE_BY_ID[p.mesh_zone];
        const cx = p.coordinates && typeof p.coordinates.x === "number" ? p.coordinates.x : zInfo ? zInfo.pos[0] : 0;
        const cy = p.coordinates && typeof p.coordinates.y === "number" ? p.coordinates.y : zInfo ? zInfo.pos[1] : 0.2;
        const cz = p.coordinates && typeof p.coordinates.z === "number" ? p.coordinates.z : zInfo ? zInfo.pos[2] : 0.1;
        const pt = new T.Vector3(cx, cy, cz);
        const nrm =
          p.coordinates && typeof p.coordinates.nx === "number"
            ? new T.Vector3(p.coordinates.nx, p.coordinates.ny, p.coordinates.nz)
            : inferFallbackNormal(T, pt, p.mesh_zone);
        pinGroup.add(
          buildSurfacePinGroup(T, {
            colorHex: triageColorHex(p.triage_level),
            point: pt,
            normal: nrm,
            isPreview: false,
          })
        );
      });
    }

    function mount2DFallback() {
      host.innerHTML = `
        <div class="bm2d-fallback-grid">
          <svg viewBox="0 0 220 260" class="bm2d-svg" role="img" aria-label="2D Anatomical Fallback Map">
            <circle class="bodymap-zone bm2d-zone" data-zone="head_neck" cx="110" cy="24" r="16" />
            <rect class="bodymap-zone bm2d-zone" data-zone="chest_port_right" x="72" y="48" width="22" height="32" rx="5" />
            <rect class="bodymap-zone bm2d-zone" data-zone="chest_central" x="96" y="48" width="28" height="36" rx="5" />
            <rect class="bodymap-zone bm2d-zone" data-zone="chest_port_left" x="126" y="48" width="22" height="32" rx="5" />
            <rect class="bodymap-zone bm2d-zone" data-zone="ruq_abdomen" x="74" y="86" width="34" height="24" rx="5" />
            <rect class="bodymap-zone bm2d-zone" data-zone="luq_abdomen" x="112" y="86" width="34" height="24" rx="5" />
            <rect class="bodymap-zone bm2d-zone" data-zone="pelvis_lower_abdomen" x="78" y="114" width="64" height="24" rx="6" />
            <rect class="bodymap-zone bm2d-zone" data-zone="lumbar_spine" x="170" y="86" width="36" height="40" rx="6" />
            <text x="188" y="80" text-anchor="middle" font-size="9" fill="#64748b">Back</text>
            <rect class="bodymap-zone bm2d-zone" data-zone="arm_right" x="42" y="52" width="20" height="52" rx="8" />
            <rect class="bodymap-zone bm2d-zone" data-zone="arm_left" x="158" y="52" width="20" height="52" rx="8" />
            <circle class="bodymap-zone bm2d-zone" data-zone="hand_right_distal" cx="52" cy="116" r="12" />
            <circle class="bodymap-zone bm2d-zone" data-zone="hand_left_distal" cx="168" cy="116" r="12" />
            <rect class="bodymap-zone bm2d-zone" data-zone="thigh_right" x="78" y="142" width="26" height="44" rx="8" />
            <rect class="bodymap-zone bm2d-zone" data-zone="thigh_left" x="116" y="142" width="26" height="44" rx="8" />
            <rect class="bodymap-zone bm2d-zone" data-zone="calf_right" x="80" y="190" width="22" height="42" rx="7" />
            <rect class="bodymap-zone bm2d-zone" data-zone="calf_left" x="118" y="190" width="22" height="42" rx="7" />
            <rect class="bodymap-zone bm2d-zone" data-zone="foot_right_distal" x="76" y="236" width="28" height="14" rx="5" />
            <rect class="bodymap-zone bm2d-zone" data-zone="foot_left_distal" x="116" y="236" width="28" height="14" rx="5" />
          </svg>
        </div>
      `;
      host.querySelectorAll(".bm2d-zone").forEach((el) => {
        el.addEventListener("click", () => {
          const z = ZONE_BY_ID[el.dataset.zone];
          if (z) selectZone(z, { x: z.pos[0], y: z.pos[1], z: z.pos[2] }, null);
        });
      });
    }

    function mount3D() {
      const T = window.OncoThree;
      const w = Math.max(240, host.clientWidth || 280);
      const h = 340;
      host.innerHTML = `<div class="bm3d-loading-badge" id="bm3d-loading-${circleId}-${mode}">Loading Sculpted 3D Anatomy…</div><div class="bm3d-hover-hud hidden" id="bm3d-hover-${circleId}-${mode}"></div>`;

      const loadingBadge = host.querySelector(`#bm3d-loading-${circleId}-${mode}`);
      const hoverHud = host.querySelector(`#bm3d-hover-${circleId}-${mode}`);

      renderer = new T.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.setSize(w, h);
      if (T.SRGBColorSpace) renderer.outputColorSpace = T.SRGBColorSpace;
      if (T.ACESFilmicToneMapping) {
        renderer.toneMapping = T.ACESFilmicToneMapping;
        renderer.toneMappingExposure = 1.04;
      }
      renderer.domElement.style.display = "block";
      renderer.domElement.style.width = "100%";
      renderer.domElement.style.height = `${h}px`;
      renderer.domElement.style.touchAction = "none";
      host.appendChild(renderer.domElement);

      scene = new T.Scene();
      scene.background = new T.Color(0xf8fafc);

      const initView = cachedView || PRESETS.front;
      camera = new T.PerspectiveCamera(38, w / h, 0.05, 30);
      camera.position.set(initView.pos[0], initView.pos[1], initView.pos[2]);

      controls = new T.OrbitControls(camera, renderer.domElement);
      controls.target.set(initView.target[0], initView.target[1], initView.target[2]);
      camera.lookAt(controls.target);
      controls.enableDamping = true;
      controls.dampingFactor = 0.08;
      controls.minDistance = 0.25;
      controls.maxDistance = 5.2;
      controls.enablePan = true;
      if (T.TOUCH) {
        controls.touches = { ONE: T.TOUCH.ROTATE, TWO: T.TOUCH.DOLLY_PAN };
      }
      controls.addEventListener("start", () => {
        camGoal = null;
        activePreset = null;
        container.querySelectorAll(".bm3d-snap").forEach((b) => b.classList.remove("active"));
      });
      controls.addEventListener("change", saveCameraState);
      controls.update();

      // BioDigital-style 3-point clinical studio lighting + soft ground shadow
      scene.add(new T.AmbientLight(0xffffff, 0.46));
      scene.add(new T.HemisphereLight(0xfdf8f5, 0x64748b, 0.78));

      const keyLight = new T.DirectionalLight(0xfffaf6, 1.24);
      keyLight.position.set(2.4, 3.4, 3.2);
      scene.add(keyLight);

      const rimLight = new T.DirectionalLight(0xcbf3ef, 0.72);
      rimLight.position.set(-2.5, 2.1, -2.6);
      scene.add(rimLight);

      const fillLight = new T.DirectionalLight(0xe0f2fe, 0.44);
      fillLight.position.set(-2.0, -0.7, 2.2);
      scene.add(fillLight);

      // Soft ground contact shadow disc beneath feet
      if (T.CircleGeometry) {
        const shadowGeo = new T.CircleGeometry(0.42, 48);
        shadowGeo.rotateX(-Math.PI / 2);
        const shadowMat = new T.MeshBasicMaterial({
          color: 0x94a3b8,
          transparent: true,
          opacity: 0.16,
          depthWrite: false,
        });
        const shadowDisc = new T.Mesh(shadowGeo, shadowMat);
        shadowDisc.position.set(0, -1.004, 0);
        scene.add(shadowDisc);
        shadowDiscMesh = shadowDisc;
      }

      bodyMeshes = [];
      skinGroups = [];
      internalNodes = [];
      internalMaterials = [];
      atlasGroups = new Map();
      atlasLoaded = false;
      activeOrganMeshes = [];
      subsitePulseEntries = [];
      focalLesionMesh = null;
      targetPulseEntries = [];

      skinMaterial = T.MeshPhysicalMaterial
        ? new T.MeshPhysicalMaterial({
            color: 0xe6cfc1,
            roughness: 0.52,
            metalness: 0.02,
            clearcoat: 0.08,
            clearcoatRoughness: 0.62,
            side: T.FrontSide || 0,
          })
        : new T.MeshStandardMaterial({
            color: 0xe6cfc1,
            roughness: 0.52,
            metalness: 0.02,
          });

      pinGroup = new T.Group();
      previewPinGroup = new T.Group();
      scene.add(pinGroup);
      scene.add(previewPinGroup);

      const loader = new T.GLTFLoader();
      if (T.MeshoptDecoder) {
        loader.setMeshoptDecoder(T.MeshoptDecoder);
      }

      loader.load(
        MODEL_URL,
        (gltf) => {
          if (disposed || !scene) return;
          const root = gltf.scene || gltf.scenes[0];
          if (!root) {
            use2dFallback = true;
            mount2DFallback();
            return;
          }

          // Normalize sculpted figure to exact standing height 2.0 units centered at (0, 0, 0)
          const box = new T.Box3().setFromObject(root);
          const size = new T.Vector3();
          const center = new T.Vector3();
          box.getSize(size);
          box.getCenter(center);
          if (size.y > 0.01) {
            const normScale = 2.0 / size.y;
            root.scale.multiplyScalar(normScale);
            root.position.sub(center.multiplyScalar(normScale));
          }
          root.updateMatrixWorld(true);

          // Walk glTF systems: separate outer sculpted skin vs internal skeleton/organs/vessels
          root.children.forEach((sysGroup) => {
            const sysName = (sysGroup.name || "").toLowerCase();
            if (sysName === "skin") {
              skinGroups.push(sysGroup);
              sysGroup.traverse((child) => {
                if (child.isMesh && child.geometry) {
                  // Preserve quantized GLB Int8 normals; computeVertexNormals() zeroes Int8Array attributes in Three.js
                  if (!child.geometry.attributes.normal) {
                    child.geometry.computeVertexNormals();
                  }
                  child.material = skinMaterial;
                  child.renderOrder = 10;
                  bodyMeshes.push(child);
                }
              });
            } else {
              internalNodes.push(sysGroup);
              sysGroup.traverse((child) => {
                if (child.isMesh && child.geometry) {
                  if (!child.geometry.attributes.normal) {
                    child.geometry.computeVertexNormals();
                  }
                  const cname = (child.name || "").toLowerCase();
                  const mat = createSystemMaterial(T, sysName, cname);
                  child.material = mat;
                  child.renderOrder = sysName === "vessels" ? 3 : sysName === "organs" ? 2 : 1;
                  internalMaterials.push(mat);
                  if (cancerFocus.target_organ_mesh.includes(cname)) {
                    targetPulseEntries.push({
                      mat,
                      colorHex:
                        cname.includes("rib") ||
                        cname.includes("clavicle") ||
                        cname.includes("sternum") ||
                        cname.includes("spine") ||
                        cname.includes("skull") ||
                        cname === "pelvis"
                          ? 0x0d9488
                          : 0x14b8a6,
                      baseEmissive: 0x000000,
                      baseIntensity: 0,
                    });
                  }
                }
              });
            }
          });
          scene.add(root);

          // Add Subcutaneous Left Chest Port & Catheter into Superior Vena Cava
          if (T.TubeGeometry && T.CatmullRomCurve3) {
            const { portGroup, materials } = buildChemoPortAssembly(T);
            scene.add(portGroup);
            internalNodes.push(portGroup);
            internalMaterials.push(...materials);
            if (cancerFocus.target_organ_mesh.includes("chemo_port_assembly")) {
              materials.forEach((mat) => {
                targetPulseEntries.push({
                  mat,
                  colorHex: 0x0ea5e9,
                  baseEmissive: mat.emissive ? mat.emissive.getHex() : 0x0284c7,
                  baseIntensity: mat.emissiveIntensity || 0.35,
                });
              });
            }
          }

          applyLayerDepth(layerPct, { keepOrganOnly: true });
          if (!cachedView && hasPrimaryFocus && !organOnlyMode) {
            camGoal = {
              pos: new T.Vector3(...cancerFocus.camera_preset.pos),
              target: new T.Vector3(...cancerFocus.camera_preset.target),
            };
          }
          if (loadingBadge) loadingBadge.remove();
          sync3dPinMarkers();
          syncPreviewPin();

          // Load segmented Multi-Organ Atlas alongside human_body.glb for Organ Only isolation
          loader.load(
            ATLAS_URL,
            (atlasGltf) => {
              if (disposed || !scene) return;
              const aRoot = atlasGltf.scene || atlasGltf.scenes[0];
              if (!aRoot) return;
              atlasRoot = aRoot;
              atlasRoot.visible = false;
              const targetOrgan = effectiveLoc ? effectiveLoc.target_organ : null;
              const targetSubsite = effectiveLoc ? effectiveLoc.cancer_subsite : null;

              aRoot.traverse((node) => {
                const nname = (node.name || "").toLowerCase();
                if (ORGAN_GROUP_TITLES[nname]) {
                  atlasGroups.set(nname, node);
                }
              });

              const TISSUE_COLORS = {
                lungs: 0xd98a9c,
                trachea_bronchi: 0xcfd8e3,
                liver: 0x9e4747,
                gallbladder_biliary: 0x4d9458,
                stomach_fundus_body: 0xd4847c,
                stomach_antrum: 0xcf7d75,
                pancreas_head: 0xdcb46c,
                pancreas_body_tail: 0xdcb46c,
                colon: 0xd4847c,
                kidney_left: 0xa24a4a,
                kidney_right: 0xa24a4a,
                bladder: 0xd8a67e,
                prostate: 0xc0808e,
                uterus_ovaries: 0xd08696,
                neuro_hn: 0xe0b4ac,
                cerebellum: 0xc99c96,
                thyroid: 0xc4767e,
                cervical_lymph_nodes: 0x5eb8a4,
                breast: 0xe2a8a4,
                axillary_lymph_nodes: 0x5eb8a4,
                chest_port: 0x4a90d9,
                spleen: 0x984660,
                lymphatic_chain: 0x5eb8a4,
              };

              atlasGroups.forEach((grp, organKey) => {
                const isTargetOrgan = organKey === targetOrgan;
                grp.traverse((ch) => {
                  if (!ch.isMesh || !ch.geometry) return;
                  ch.geometry.computeVertexNormals();
                  const subName = (ch.name || "").toLowerCase();
                  const isHitSubsite = Boolean(isTargetOrgan && targetSubsite && subName === targetSubsite);
                  const baseCol =
                    TISSUE_COLORS[subName] ||
                    TISSUE_COLORS[organKey] ||
                    (ch.material && ch.material.color ? ch.material.color.getHex() : 0xd98a9c);
                  const MatCtor = T.MeshPhysicalMaterial || T.MeshStandardMaterial;
                  const matOpts = {
                    color: isHitSubsite ? 0xf43f5e : baseCol,
                    emissive: isHitSubsite ? 0xe11d48 : 0x000000,
                    emissiveIntensity: isHitSubsite ? 0.36 : 0.0,
                    roughness: isHitSubsite ? 0.34 : 0.42,
                    metalness: subName === "chest_port" ? 0.25 : 0.03,
                    flatShading: false,
                    transparent: true,
                    opacity: isHitSubsite ? 0.90 : targetSubsite ? 0.68 : 0.86,
                    depthWrite: true,
                  };
                  if (T.MeshPhysicalMaterial) {
                    matOpts.clearcoat = isHitSubsite ? 0.36 : 0.25;
                    matOpts.clearcoatRoughness = 0.38;
                    matOpts.sheen = 0.35;
                    matOpts.sheenRoughness = 0.55;
                    matOpts.sheenColor = new T.Color(isHitSubsite ? 0xfda4af : 0xfff1f2);
                  }
                  const mat = new MatCtor(matOpts);
                  ch.material = mat;
                  ch.renderOrder = isHitSubsite ? 12 : 11;
                  if (isTargetOrgan) {
                    activeOrganMeshes.push(ch);
                    if (isHitSubsite || !targetSubsite) {
                      subsitePulseEntries.push({
                        mat,
                        colorHex: isHitSubsite ? 0xe11d48 : 0xd97706,
                      });
                    }
                  }
                });
              });

              scene.add(atlasRoot);
              atlasLoaded = true;
              if (organOnlyMode && effectiveLoc && atlasGroups.has(effectiveLoc.target_organ)) {
                applyOrganIsolationState(!cachedView);
              } else if (organOnlyMode) {
                organOnlyMode = false;
                applyLayerDepth(layerPct);
              }
            },
            undefined,
            () => {
              // Silent graceful fallback to body X-Ray when atlas fails
              atlasLoaded = false;
            }
          );
        },
        undefined,
        () => {
          if (disposed) return;
          use2dFallback = true;
          const toggleBtn = container.querySelector(".bm3d-toggle-2d");
          if (toggleBtn) toggleBtn.textContent = "3D View";
          mount2DFallback();
          ns.notify.toast("3D anatomy mesh unavailable — switched to 2D anatomical view", "info");
        }
      );

      const raycaster = new T.Raycaster();
      const pointer = new T.Vector2();
      let downPos = null;

      function getPointerNDC(e) {
        const rect = renderer.domElement.getBoundingClientRect();
        pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
        pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      }

      function computeWorldNormal(hit) {
        if (!hit.face || !hit.face.normal) return null;
        return hit.face.normal.clone().transformDirection(hit.object.matrixWorld).normalize();
      }

      renderer.domElement.addEventListener("pointermove", (e) => {
        const rayTargets = organOnlyMode && activeOrganMeshes.length ? activeOrganMeshes : bodyMeshes;
        if (!rayTargets.length || !hoverHud) return;
        getPointerNDC(e);
        raycaster.setFromCamera(pointer, camera);
        const hits = raycaster.intersectObjects(rayTargets, false);
        if (hits.length > 0) {
          const hit = hits[0];
          const meshKey = (hit.object?.name || "").toLowerCase();
          if (organOnlyMode && SUBSITE_LABELS[meshKey]) {
            hoverHud.textContent = SUBSITE_LABELS[meshKey];
          } else {
            const zone = mapSurfacePointToZone(hit.point, computeWorldNormal(hit));
            hoverHud.textContent =
              layerPct >= 30 && zone.zone === "chest_port_left"
                ? `${zone.label} (Port + SVC Visible)`
                : zone.label;
          }
          hoverHud.classList.remove("hidden");
          renderer.domElement.style.cursor = "crosshair";
        } else {
          hoverHud.classList.add("hidden");
          renderer.domElement.style.cursor = "grab";
        }
      });

      renderer.domElement.addEventListener("pointerleave", () => {
        if (hoverHud) hoverHud.classList.add("hidden");
      });

      renderer.domElement.addEventListener("pointerdown", (e) => {
        downPos = { x: e.clientX, y: e.clientY };
      });

      renderer.domElement.addEventListener("pointerup", (e) => {
        const rayTargets = organOnlyMode && activeOrganMeshes.length ? activeOrganMeshes : bodyMeshes;
        if (!downPos || !rayTargets.length) return;
        const dist = Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y);
        if (dist > 8) return; // Drag orbit, not tap
        getPointerNDC(e);
        raycaster.setFromCamera(pointer, camera);
        const hits = raycaster.intersectObjects(rayTargets, false);
        if (hits.length > 0) {
          const hit = hits[0];
          const wNormal = computeWorldNormal(hit) || new T.Vector3(0, 0, 1);
          const spec = mapSurfacePointToZone(hit.point, wNormal);
          selectZone(
            spec,
            {
              x: Number(hit.point.x.toFixed(3)),
              y: Number(hit.point.y.toFixed(3)),
              z: Number(hit.point.z.toFixed(3)),
              nx: Number(wNormal.x.toFixed(3)),
              ny: Number(wNormal.y.toFixed(3)),
              nz: Number(wNormal.z.toFixed(3)),
            },
            { x: wNormal.x, y: wNormal.y, z: wNormal.z }
          );
        }
      });

      if (typeof ResizeObserver !== "undefined") {
        resizeObs = new ResizeObserver(() => {
          if (!renderer || !camera || !host) return;
          const nw = Math.max(220, host.clientWidth || 280);
          const nh = nw < 360 ? 290 : 340;
          renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
          camera.aspect = nw / nh;
          camera.updateProjectionMatrix();
          renderer.setSize(nw, nh, false);
          renderer.domElement.style.height = `${nh}px`;
        });
        resizeObs.observe(host);
      }

      const animate = (now) => {
        if (disposed) return;
        animId = requestAnimationFrame(animate);
        const wave = 0.5 + 0.5 * Math.sin((now || 0) * 0.0036);
        if (subsitePulseEntries.length && organOnlyMode) {
          subsitePulseEntries.forEach((entry) => {
            entry.mat.emissive.setHex(entry.colorHex);
            entry.mat.emissiveIntensity = Number((0.36 + 0.42 * wave).toFixed(3));
          });
        }
        if (focalLesionMesh && focalLesionMesh.material && organOnlyMode) {
          focalLesionMesh.material.emissiveIntensity = Number((0.7 + 0.55 * wave).toFixed(3));
          const s = 0.92 + 0.16 * wave;
          focalLesionMesh.scale.set(s, s, s);
        }
        if (targetPulseEntries.length) {
          const activePulse = layerPct > 0 && !organOnlyMode;
          targetPulseEntries.forEach((entry) => {
            if (activePulse) {
              entry.mat.emissive.setHex(entry.colorHex);
              entry.mat.emissiveIntensity = Number((0.18 + 0.32 * wave).toFixed(3));
            } else {
              entry.mat.emissive.setHex(entry.baseEmissive);
              entry.mat.emissiveIntensity = entry.baseIntensity;
            }
          });
        }
        if (camGoal && camera && controls) {
          camera.position.lerp(camGoal.pos, 0.14);
          controls.target.lerp(camGoal.target, 0.14);
          if (camera.position.distanceTo(camGoal.pos) < 0.008 && controls.target.distanceTo(camGoal.target) < 0.008) {
            camera.position.copy(camGoal.pos);
            controls.target.copy(camGoal.target);
            camGoal = null;
            saveCameraState();
          }
        }
        controls.update();
        renderer.render(scene, camera);
      };
      animate();
    }

    function snapCamera(preset) {
      if (!camera || !controls || !window.OncoThree) return;
      const T = window.OncoThree;
      if (preset === "primary") {
        if (effectiveLoc && atlasLoaded && atlasGroups.has(effectiveLoc.target_organ)) {
          organOnlyMode = true;
          applyOrganIsolationState(true);
          activePreset = "primary";
          container.querySelectorAll(".bm3d-snap").forEach((b) => b.classList.toggle("active", b.dataset.snap === "primary"));
          return;
        }
        const p = cancerFocus.camera_preset;
        organOnlyMode = false;
        applyLayerDepth(p.xray_opacity);
        activePreset = "primary";
        camGoal = { pos: new T.Vector3(...p.pos), target: new T.Vector3(...p.target) };
        container.querySelectorAll(".bm3d-snap").forEach((b) => b.classList.toggle("active", b.dataset.snap === "primary"));
        return;
      }
      // Returning to Front / Back / Hands / Port exits Organ Only cleanly
      organOnlyMode = false;
      applyLayerDepth(layerPct);
      const p = PRESETS[preset];
      if (!p) return;
      activePreset = preset;
      camGoal = { pos: new T.Vector3(...p.pos), target: new T.Vector3(...p.target) };
      viewStateCache.set(viewKey, { pos: [...p.pos], target: [...p.target], snap: preset, layerPct, organOnlyMode: false });
      container.querySelectorAll(".bm3d-snap").forEach((b) => {
        b.classList.toggle("active", b.dataset.snap === preset);
      });
    }

    if (use2dFallback) mount2DFallback();
    else {
      host.innerHTML = `<div class="bm3d-loading-badge">Loading 3D Engine &amp; Anatomy…</div>`;
      ensureThreeLoaded()
        .then(() => {
          if (disposed) return;
          if (!window.OncoThree || !window.OncoThree.WebGLRenderer) {
            use2dFallback = true;
            mount2DFallback();
            return;
          }
          mount3D();
        })
        .catch(() => {
          if (disposed) return;
          use2dFallback = true;
          mount2DFallback();
        });
    }
    renderPinsList();

    container.querySelector("#bm3d-layer-slider")?.addEventListener("input", (e) => {
      applyLayerDepth(e.target.value);
    });
    container.querySelectorAll(".bm3d-layer-quick").forEach((b) => {
      b.addEventListener("click", () => applyLayerDepth(b.dataset.layer));
    });
    container.querySelector("#bm3d-organ-only-btn")?.addEventListener("click", () => {
      if (!effectiveLoc || !atlasLoaded || !atlasGroups.has(effectiveLoc.target_organ)) {
        organOnlyMode = false;
        applyLayerDepth(Math.max(layerPct, 55));
        ns.notify.toast("Showing translucent X-Ray view (no isolated sub-organ mapped)", "info");
        return;
      }
      organOnlyMode = !organOnlyMode;
      if (organOnlyMode) {
        applyOrganIsolationState(true);
        activePreset = "primary";
        container.querySelectorAll(".bm3d-snap").forEach((b) => b.classList.toggle("active", b.dataset.snap === "primary"));
      } else {
        applyLayerDepth(Math.max(layerPct, 55));
      }
    });

    container.querySelectorAll(".bm3d-snap").forEach((b) => {
      b.addEventListener("click", () => snapCamera(b.dataset.snap));
    });
    container.querySelectorAll(".bm3d-zoom").forEach((b) => {
      b.addEventListener("click", () => {
        if (!camera || !controls) return;
        const factor = b.dataset.dir === "in" ? 0.78 : 1.28;
        const basePos = camGoal ? camGoal.pos.clone() : camera.position.clone();
        const baseTarget = camGoal ? camGoal.target.clone() : controls.target.clone();
        const dir = basePos.sub(baseTarget).multiplyScalar(factor);
        const dist = dir.length();
        if (dist >= 0.25 && dist <= 5.2) {
          camGoal = { target: baseTarget, pos: baseTarget.clone().add(dir) };
        }
      });
    });

    container.querySelector(".bm3d-toggle-2d")?.addEventListener("click", (e) => {
      if (use2dFallback && !hasWebGL()) {
        ns.notify.toast("3D WebGL is unavailable on this browser — using 2D anatomical view", "info");
        return;
      }
      use2dFallback = !use2dFallback;
      e.target.textContent = use2dFallback ? "3D View" : "2D Tap";
      if (animId) cancelAnimationFrame(animId);
      if (controls) controls.dispose();
      if (renderer) renderer.dispose();
      if (use2dFallback) mount2DFallback();
      else {
        host.innerHTML = `<div class="bm3d-loading-badge">Loading 3D Engine &amp; Anatomy…</div>`;
        ensureThreeLoaded()
          .then(() => {
            if (disposed) return;
            if (!window.OncoThree || !window.OncoThree.WebGLRenderer) {
              use2dFallback = true;
              mount2DFallback();
              return;
            }
            mount3D();
          })
          .catch(() => {
            if (!disposed) {
              use2dFallback = true;
              mount2DFallback();
            }
          });
      }
    });

    container.querySelectorAll(".bm3d-cyc-flt").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectedCycleFilter = btn.dataset.cyc || "all";
        container.querySelectorAll(".bm3d-cyc-flt").forEach((x) => x.classList.toggle("active", x === btn));
        sync3dPinMarkers();
        renderPinsList();
      });
    });

    const sevSlider = container.querySelector("#bm3d-sev");
    const sevVal = container.querySelector("#bm3d-sev-v");
    if (sevSlider && sevVal) {
      const syncSev = () => {
        sevVal.textContent = ns.craft?.formatRatingMeaning?.("severity", sevSlider.value) || sevSlider.value;
      };
      syncSev();
      sevSlider.oninput = syncSev;
    }
    ns.craft?.initCharLimits?.(container);

    container.querySelectorAll("#bm3d-sens-chips .flag-chip").forEach((b) => {
      b.addEventListener("click", () => {
        selectedSensation = b.dataset.sens;
        container.querySelectorAll("#bm3d-sens-chips .flag-chip").forEach((x) => x.classList.toggle("selected", x === b));
      });
    });

    container.querySelectorAll("#bm3d-dur-chips .flag-chip").forEach((b) => {
      b.addEventListener("click", () => {
        selectedDuration = b.dataset.dur;
        container.querySelectorAll("#bm3d-dur-chips .flag-chip").forEach((x) => x.classList.toggle("selected", x === b));
      });
    });

    const sheetEl = container.querySelector("#bm3d-sheet");
    if (sheetEl) ns.craft?.bindSpringBackSheet?.(sheetEl);

    const saveBtn = container.querySelector("#bm3d-save-btn");
    saveBtn?.addEventListener("click", async () => {
      if (!selectedZone) {
        ns.notify.toast("Tap any anatomical region on the body map first", "info");
        return;
      }
      const runSave = async () => {
        const created = await ns.api.post(`/api/care-circles/${circleId}/pain-pins`, {
          mesh_zone: selectedZone.zone,
          mesh_label: selectedZone.label,
          coordinates: {
            x: selectedCoords.x,
            y: selectedCoords.y,
            z: selectedCoords.z,
          },
          severity: parseInt(container.querySelector("#bm3d-sev")?.value || "5", 10),
          sensation: selectedSensation,
          duration: selectedDuration,
          notes: container.querySelector("#bm3d-note")?.value.trim() || null,
        });
        pins.unshift(created);
        selectedZone = null;
        selectedNormal = null;
        const noteEl = container.querySelector("#bm3d-note");
        if (noteEl) noteEl.value = "";
        const lbl = container.querySelector("#bm3d-picked-label");
        if (lbl) lbl.textContent = "Tap any zone on the 3D body to drop a symptom pin";
        const formFields = container.querySelector("#bm3d-form-fields");
        if (formFields) formFields.classList.add("hidden");
        syncPreviewPin();
        renderPinsList();
        sync3dPinMarkers();
        if (onPinsChanged) onPinsChanged(pins, created);
        ns.notify.toast(
          created.triage_level === "red"
            ? "RED Alert zone pinned — care team notified"
            : "3D Pain Pin saved with patient guidance",
          created.triage_level === "red" ? "error" : "success",
          4500
        );
      };
      try {
        if (ns.craft?.withButtonProgress) {
          await ns.craft.withButtonProgress(saveBtn, runSave, {
            loadingLabel: "Saving pin…",
            doneLabel: "Pinned",
          });
        } else {
          await runSave();
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    activeInstances.set(container, {
      cleanup: () => {
        disposed = true;
        saveCameraState();
        if (animId) cancelAnimationFrame(animId);
        if (resizeObs) resizeObs.disconnect();
        if (pinGroup) disposeGroupChildren(pinGroup);
        if (previewPinGroup) disposeGroupChildren(previewPinGroup);
        if (controls) controls.dispose();
        if (renderer) renderer.dispose();
      },
    });
  }

  ns.bodymap3d = {
    mount,
    requestOrganFocus,
    ZONES,
    SUBSITE_LABELS,
    ORGAN_GROUP_TITLES,
    CANCER_ANATOMY_MAP,
    resolveCancerAnatomy,
    mapSurfacePointToZone,
  };
})(window.LanApp);
