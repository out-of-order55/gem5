"""Versioned common FDIP+PDIP baseline definition; data reuse needs provenance."""
import hashlib


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


BASELINE_VERSION = 'fdip-pdip-unified-trigger-v1'
BASELINE_KEY = 'unified-trigger'
BASELINE_PROFILE = (512, 8, ('--pdip-training-probability', '25'))
BASELINE_PARAMS = {
    'monitor_only': False, 'enabled': True, 'table_sets': 512,
    'table_assoc': 8, 'tag_bits': 10, 'training_probability': 25,
    'targets_per_entry': 2, 'source_relative_target_encoding': False,
    'timely_trigger': False, 'pdip_debug_db': '',
}
# Retain the original definition for historical analyzers and frozen runs.
# New experiments use the separately versioned raw-VA/32KiB definition.
RAW_VA_BASELINE_VERSION = 'fdip-pdip-unified-raw-va-ptw32-v2'
RAW_VA_BASELINE_PROFILE = (
    512, 8, ('--pdip-training-probability', '25', '--pdip-virtual-targets',
             '--no-pdip-target-encoding-usefulness-feedback',
             '--ptw-cache-size', '32KiB'),
)
RAW_VA_BASELINE_PARAMS = {
    **BASELINE_PARAMS, 'pdip_key_mode': BASELINE_KEY, 'virtual_targets': True,
    'target_encoding_usefulness_feedback': False,
    'event_trigger_training': False,
    'buffered_trigger_training': False, 'use_trigger_position': False,
    'target_dictionary': False, 'target_dictionary_xor_index': False,
    'fec_filter_confirmation': False, 'fec_bloom_filter': False,
    'call_cond_monitor': False, 'row_replacement': 'max-confidence',
}
# Keep v2 immutable for historical data. Event training changes the source
# row, so it is a new semantic version even with identical table geometry.
EVENT_TRIGGER_BASELINE_VERSION = 'fdip-pdip-event-trigger-raw-va-ptw32-v3'
EVENT_TRIGGER_BASELINE_PROFILE = (
    RAW_VA_BASELINE_PROFILE[0], RAW_VA_BASELINE_PROFILE[1],
    (*RAW_VA_BASELINE_PROFILE[2], '--pdip-event-trigger-training'),
)
EVENT_TRIGGER_BASELINE_PARAMS = {
    **RAW_VA_BASELINE_PARAMS, 'event_trigger_training': True,
}
# Current default: signed source-to-target line displacement, preserving full VA.
# v4 used absolute VA34; retain its definition as historical provenance.
# Historical definitions above are read-only provenance for archived data.
ABSOLUTE_VA34_BASELINE_VERSION = 'fdip-pdip-event-trigger-va34-44k-4096-v4'
XOR34_BASELINE_VERSION = 'fdip-pdip-event-trigger-xor34-44k-4096-v5'
RAW34_BASELINE_VERSION = 'fdip-pdip-event-trigger-delta34-44k-4096-v6'
RAW34_BASELINE_PROFILE = (
    512, 8,
    ('--pdip-training-probability', '25', '--pdip-event-trigger-training',
     '--pdip-row-replacement', 'nru',
     '--no-pdip-target-encoding-usefulness-feedback',
     '--ptw-cache-size', '32KiB'),
)
RAW34_BASELINE_PARAMS = {
    **BASELINE_PARAMS, 'pdip_key_mode': BASELINE_KEY,
    'target_address_bits': 34, 'target_mask_bits': 4,
    'target_encoding_confidence_bits': 0,
    'target_encoding_usefulness_feedback': False,
    'buffered_trigger_training': False, 'event_trigger_training': True,
    'use_trigger_position': False, 'row_replacement': 'nru',
}
ARMS = (
    ('baseline', 'baseline', BASELINE_KEY),
    ('t0c-context', 'T0C', 't0c-context'),
    ('t1a-context', 'T1a', 't1a-context'),
    ('t1b-context', 'T1b', 't1b-context'),
    ('t1-context', 'T1', 't1-context'),
    ('t2-context', 'T2', 't2-context'),
    ('t3-context', 'T3', 't3-context'),
)
BATCHES = (ARMS[:4], ARMS[4:])
KEY_DEFINITIONS = {
    'baseline': 'T0: trigger', 'T0C': 'trigger + cause',
    'T1a': 'trigger + CFI type', 'T1b': 'trigger + predicted successor',
    'T1': 'trigger + CFI type + predicted successor',
    'T2': 'T1 + previous CFI 1', 'T3': 'T2 + previous CFI 2',
}
