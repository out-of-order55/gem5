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
ARMS = (
    ('baseline', 'baseline', BASELINE_KEY),
    ('t0c-context', 'T0C', 't0c-context'),
    ('t1a-context', 'T1a', 't1a-context'),
    ('t1b-context', 'T1b', 't1b-context'),
    ('t1-context', 'T1', 't1-context'),
    ('t2-context', 'T2', 't2-context'),
    ('t3-context', 'T3', 't3-context'),
)
BATCHES = (ARMS[:2], ARMS[2:4], ARMS[4:6], ARMS[6:])
KEY_DEFINITIONS = {
    'baseline': 'T0: trigger', 'T0C': 'trigger + cause',
    'T1a': 'trigger + CFI type', 'T1b': 'trigger + predicted successor',
    'T1': 'trigger + CFI type + predicted successor',
    'T2': 'T1 + previous CFI 1', 'T3': 'T2 + previous CFI 2',
}
