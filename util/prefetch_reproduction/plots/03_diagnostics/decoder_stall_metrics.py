"""Validate and read the common-denominator, once-per-core decode counters."""


def decoder_stall_metrics(block, cpu, observer=None):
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
    return result
