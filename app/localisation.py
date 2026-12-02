"""Display glosses only. Never rewrite stored reasons or user content."""
REASONS = {
 'POPULATION':'Population does not meet project criteria', 'INDEX_TEST':'Intervention, exposure or index test does not meet project criteria',
 'COMPARATOR':'Comparator does not meet project criteria','OUTCOME':'Outcome does not meet project criteria',
 'STUDY_DESIGN':'Study design does not meet project criteria','DOCUMENT_TYPE':'Ineligible document type',
 'INSUFFICIENT_INFORMATION':'Insufficient information against project criteria','OTHER':'Other (justify)',
 '1':'Prognosis rather than diagnosis','2':'Treatment response rather than diagnosis',
 '3':'Molecular mechanism without biomarker assessment','4':'Main biomarker is not miRNA',
 '5':'Not an eligible primary study','6':'No relevant human clinical cohort','7':'Ineligible matrix',
 '8':'No relevant gastric cancer population','9':'No relevant miRNA assessment',
 'NON_ORIGINAL':'Not primary research','REVIEW_METAANALYSIS':'Review or meta-analysis',
 'CONFERENCE_ABSTRACT_ONLY':'Conference abstract only','NON_HUMAN':'Non-human',
 'NON_GASTRIC_CANCER':'No gastric cancer population','NON_MIRNA':'Not miRNA',
 'NON_BLOOD_MATRIX':'Non-blood matrix','TISSUE_ONLY':'Tissue only','NON_DIAGNOSTIC_ENDPOINT':'Non-diagnostic outcome',
 'PROGNOSIS_ONLY':'Prognosis only','THERAPY_RESPONSE_ONLY':'Treatment response only',
 'TREATMENT_RESISTANCE_ONLY':'Resistance only','PRECLINICAL_ONLY':'Preclinical only'
}

def reason_label(reason_id, literal):
    # Custom labels are investigator-authored and remain literal.
    return REASONS.get(reason_id,literal)
