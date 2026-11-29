"""
Standard Guru Nanak Ramgarhia Sikh Hospital (Murang'a Road, Pangani, Nairobi)
Multi-Specialty Diagnoses & Clinical Classifications.

Covers the hospital's real clinical departments and specialist clinics:
- Emergency & Trauma Care (24/7)
- Internal Medicine & General Outpatient
- Cardiology
- General Surgery & Orthopaedics
- Maternity, Obstetrics & Gynaecology
- Paediatrics & Child Health
- Urology
- Dermatology
- Dental Clinic
- Optical / Eye Clinic
- Physiotherapy & Rehabilitation
- Nutrition, Dietetics & Preventive Wellness
"""

HOSPITAL_DIAGNOSES = [
    # Internal Medicine & Cardiology
    "Essential Hypertension",
    "Type 2 Diabetes Mellitus",
    "Type 1 Diabetes Mellitus",
    "Congestive Heart Failure",
    "Ischemic Heart Disease",
    "Atrial Fibrillation / Cardiac Arrhythmia",
    "Dyslipidemia / Hypercholesterolemia",
    "Iron Deficiency Anemia",
    "Chronic Kidney Disease (Stage 2–3)",
    "Hypothyroidism",
    "Hyperthyroidism (Graves' Disease)",
    "Gout / Hyperuricemia",
    # Respiratory, ENT & Infectious Diseases
    "Upper Respiratory Tract Infection (URTI)",
    "Community-Acquired Pneumonia",
    "Acute Bronchitis",
    "Bronchial Asthma",
    "Chronic Obstructive Pulmonary Disease (COPD)",
    "Acute Tonsillitis / Pharyngitis",
    "Allergic Rhinitis",
    "Acute Bacterial Sinusitis",
    "Uncomplicated Malaria (P. falciparum)",
    "Enteric (Typhoid) Fever",
    "Acute Gastroenteritis",
    "Viral Febrile Illness",
    "Pulmonary Tuberculosis",
    # Gastroenterology
    "Peptic Ulcer Disease (PUD)",
    "Gastroesophageal Reflux Disease (GERD)",
    "Acute Cholecystitis / Gallstones",
    "Irritable Bowel Syndrome (IBS)",
    "Acute Viral Hepatitis",
    "Hemorrhoids",
    # Maternity, Obstetrics & Gynaecology
    "Antenatal Care (Normal Pregnancy)",
    "High-Risk Antenatal Care",
    "Pre-eclampsia / Gestational Hypertension",
    "Gestational Diabetes Mellitus",
    "Postnatal Care & Delivery Follow-up",
    "Uterine Fibroids (Leiomyoma)",
    "Pelvic Inflammatory Disease (PID)",
    "Polycystic Ovary Syndrome (PCOS)",
    # Paediatrics & Child Health
    "Paediatric URTI / Bronchiolitis",
    "Paediatric Acute Diarrheal Disease",
    "Paediatric Febrile Seizures",
    "Acute Otitis Media",
    "Childhood Immunization & Growth Monitoring",
    # Emergency, General Surgery & Orthopaedics
    "Acute Appendicitis",
    "Inguinal / Umbilical Hernia",
    "Closed Limb Fracture (Orthopaedic)",
    "Soft Tissue Trauma & Laceration Repair",
    "Osteoarthritis (Knee / Hip)",
    "Lumbar Disc Herniation / Sciatica",
    "Cervical Spondylosis",
    # Urology
    "Urinary Tract Infection (UTI)",
    "Acute Pyelonephritis",
    "Renal Calculi (Kidney Stones)",
    "Benign Prostatic Hyperplasia (BPH)",
    "Acute / Chronic Prostatitis",
    # Dermatology
    "Atopic Dermatitis / Eczema",
    "Dermatophytosis (Tinea / Fungal Skin Infection)",
    "Acne Vulgaris",
    "Urticaria / Allergic Skin Rash",
    "Cellulitis / Soft Tissue Infection",
    # Dental Clinic
    "Dental Caries (Tooth Decay)",
    "Acute Pulpitis / Toothache",
    "Gingivitis / Periodontitis",
    "Impacted Wisdom Tooth (Third Molar)",
    "Periapical Dental Abscess",
    # Optical / Eye Clinic
    "Refractive Error (Myopia / Astigmatism)",
    "Bilateral Senile Cataract",
    "Primary Open-Angle Glaucoma",
    "Allergic / Bacterial Conjunctivitis",
    "Diabetic Retinopathy",
    # Physiotherapy, Rehabilitation & Nutrition/Wellness
    "Post-Fracture Physiotherapy Rehabilitation",
    "Post-Stroke Physical Rehabilitation",
    "Adhesive Capsulitis (Frozen Shoulder)",
    "Migraine Headache",
    "Metabolic Syndrome & Nutritional Counseling",
    "Preventive Executive Wellness Screening",
]

# Backward-compatible alias for existing imports
HOSPICE_DIAGNOSES = HOSPITAL_DIAGNOSES
