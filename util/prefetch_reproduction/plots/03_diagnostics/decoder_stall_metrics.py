"""Validate and read the common-denominator, once-per-core decode counters."""


def decoder_stall_metrics(block, cpu, observer=None, correct_path=False):
    keys = ('measuredActiveCycles', 'productiveCycles', 'noOutputCycles',
            'icacheNoOutputCycles', 'itlbNoOutputCycles', 'backendNoOutputCycles',
            'recoveryNoOutputCycles', 'otherNoOutputCycles')
    result = {key: int(block[cpu + '.decode.' + key]) for key in keys}
    active, productive, total, lines = (result[k] for k in keys[:4])
    assert all(v >= 0 for v in result.values()), result
    assert active == productive + total, result
    assert total == sum(result[k] for k in keys[3:]), result
    assert active <= block[cpu + '.numCycles'], result
    result.update(D=total, L=lines)
    if observer:
        for key in ('decodeEmptyMatchedCycles', 'decodeEmptyUnmatchedCycles', 'fecDecodeEmptyCycles'):
            result[key] = int(block[observer + '.' + key])
        matched, unmatched, fec = (result[k] for k in (
            'decodeEmptyMatchedCycles', 'decodeEmptyUnmatchedCycles', 'fecDecodeEmptyCycles'))
        assert lines == matched + unmatched, result
        assert 0 <= fec <= matched <= lines <= total <= active, result
        assert fec <= block[observer + '.fecDecodeStallCycles'], result
        result.update(F=fec, unconfirmed_or_unassociated_line_cycles=lines - fec,
                      F_over_D=fec / total if total else None,
                      L_over_D=lines / total if total else None,
                      F_over_L=fec / lines if lines else None)
    if correct_path:
        cp_keys = ('cpNoOutputCycles', 'cpLineWaitCycles', 'cpFecLineWaitCycles',
                   'cpUnconfirmedLineWaitCycles', 'cpItlbCycles', 'cpBackendCycles',
                   'cpRecoveryCycles', 'cpOtherCycles', 'pathDiscardedCycles',
                   'pathUnsupportedCycles', 'pathPendingCycles')
        result.update({k: int(block[cpu + '.decode.' + k]) for k in cp_keys})
        cp_d, cp_l, cp_f = (result[k] for k in cp_keys[:3])
        assert all(result[k] >= 0 for k in cp_keys), result
        assert total == cp_d + sum(result[k] for k in cp_keys[-3:]), result
        assert cp_d == cp_l + sum(result[k] for k in cp_keys[3:8]), result
        assert 0 <= cp_f <= cp_l <= cp_d <= total, result
        result.update(raw_D=total, raw_L=lines, D=cp_d, L=cp_l, F=cp_f,
                      confirmed_line_cycles_not_FEC=cp_l - cp_f,
                      F_over_D=cp_f / cp_d if cp_d else None,
                      L_over_D=cp_l / cp_d if cp_d else None,
                      F_over_L=cp_f / cp_l if cp_l else None)
        result.pop('unconfirmed_or_unassociated_line_cycles', None)
    return result
