# Scientific scoring boundary

The software version of MIRIPS v2 is not the version of the investigator's
frozen scientific analysis.

The retained `app/mirips_core/scoring_v1.py` is a legacy algorithm. Its combination
of replication, validation, clinical information, AUC, sample size and direction
does **not** implement the official eight-domain MIRIPS v1.4.6 framework.
Median AUC and N_EFF do not substitute for Performance/Precision rules.
Supporting publication counts do not establish independent cohorts.

The legacy engine and extended legacy utilities retain their calculations.
Generic projects do not invoke that engine. Legacy access is explicitly warned
and requires separately authorized local reference assets, not shipped here.
Reproducing old outputs is not validation of official v1.4.6 or a new freeze.

Demo charts never call the scoring pipeline. Their indices are fictional,
not scientific scores. Official scoring, ranking, PRISMA, QUADAS-3, ratifications
and frozen research datasets are not modified by this software release.

Adapting the app to a current scientific scoring contract would need separate
authorization, specifications, evidence mapping and validation.
