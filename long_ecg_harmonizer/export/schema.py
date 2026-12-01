"""Harmonized file layout LEH-1.0 (Long ECG Harmonizer, version 1.0 of the schema).

/                         attrs: schema, tool, tool_version, created_utc
/metadata                 attrs: subject_id, pseudonymised, device, start_time, date_shift_days,
                                 source_file, source_format, source_sha256, source_lead,
                                 source_fs, duration_s
/signal/ECG               int16 [n]   attrs: fs (500), gain (adu per mV), baseline, unit, lead_name,
                                           clip_value, source_fs
/beats/<column>           one 1-D dataset per column, one row per beat (see BEAT_COLUMNS)
/beats/sqi/<feature>      float32 beat and window features used by the classifier
/beats/proba/p_good|p_medium|p_bad  float32 LightGBM class probabilities (only with classifier lightgbm)
/quality/segments/<col>   run-length quality: start_s, end_s, class, reason
/quality/per_second       uint8 [ceil(duration)]   class per second
/quality                  attrs: summary values (hours per class, usable hours, ...)
/annotations/bookmarks    time_s, text
/annotations/edits        start_s, end_s, label, time_utc (expert relabelling; empty in 1.0)
/annotations/source_events onset_s, duration_s, text (e.g. EDF+ annotations)
/display_pyramid/<f>_min  int16 min/max envelopes for fast reopening (attrs factor)
/display_pyramid/<f>_max
/provenance               attrs: algorithm, algorithm_version, classifier, model, rules_json, smoothing,
                                 detectors, harmonize_fs, resampling, analysis_time_s

Label codes: 0 = not analysed, 1 = Good, 2 = Medium, 3 = Bad.
"""
SCHEMA = "LEH-1.0"
HARMONIZED_FS = 500.0
SIGNAL_GAIN = 500.0          # adu per mV -> 2 uV resolution, +/- 65.5 mV range
CLIP_VALUE = 32767           # samples at the source converter limits are stored as +/- CLIP_VALUE

LABELS = {0: "not analysed", 1: "Good", 2: "Medium", 3: "Bad"}

BEAT_COLUMNS = {             # name: dtype
    "r_sample": "int64",     # sample index in /signal/ECG (500 Hz)
    "r_time_s": "float64",
    "label": "uint8",        # exported label (expert layer where edited, else algorithm)
    "label_algorithm": "uint8",
    "reason": "uint16",      # reason-code bitmask (see REASON_BITS)
    "cluster": "int16",
    "confirmed": "uint8",    # confirmed by both R-peak detectors
    "classify_ok": "uint8",  # suitable for beat classification
    "rr_only_ok": "uint8",   # suitable for RR analysis
    "qtc_ok": "uint8",       # suitable for QTc measurement
}
SEGMENT_COLUMNS = {"start_s": "float64", "end_s": "float64", "class": "uint8", "reason": "uint16"}

REASON_BITS = {0: "flat", 1: "clipping", 2: "amplitude", 3: "no_qrs_spectrum", 4: "detectors_disagree",
               5: "rr_implausible", 6: "hf_noise", 7: "baseline_wander", 8: "morphology_inconsistent",
               9: "low_qrs_snr", 15: "no_beats"}
R_NO_BEATS = 1 << 15

REQUIRED = {
    "groups": ["metadata", "signal", "beats", "quality", "quality/segments", "annotations", "provenance"],
    "datasets": ["signal/ECG", "quality/per_second"] + [f"beats/{c}" for c in BEAT_COLUMNS]
                + [f"quality/segments/{c}" for c in SEGMENT_COLUMNS],
    "root_attrs": ["schema", "tool", "tool_version", "created_utc"],
    "signal_attrs": ["fs", "gain", "baseline", "unit", "lead_name", "clip_value", "source_fs"],
    "metadata_attrs": ["subject_id", "pseudonymised", "start_time", "source_file", "source_format",
                       "source_sha256", "source_lead", "source_fs", "duration_s"],
    "provenance_attrs": ["algorithm", "algorithm_version", "classifier", "rules_json", "harmonize_fs",
                         "resampling"],
}
