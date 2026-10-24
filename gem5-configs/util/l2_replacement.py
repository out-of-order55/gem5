"""DRRIP geometry is based on physical ways, including reserved ways."""
from m5.objects import BRRIPRP, DRRIPRP, RRIPRP


def make_drrip(cache):
    ways = int(cache.assoc)
    sets = int(cache.size) // (64 * ways)
    # One leader per policy in each 32-set region: 32 leaders per policy
    # for the configured 1024-set L2. Contiguous physical ways share a team.
    if sets < 32 or sets % 32:
        raise ValueError("DRRIP requires a multiple of 32 physical 64B sets")
    return DRRIPRP(
        constituency_size=32 * ways, team_size=ways,
        replacement_policy_a=BRRIPRP(num_bits=2, hit_priority=True, btp=3),
        replacement_policy_b=RRIPRP(num_bits=2, hit_priority=True, btp=100),
    )
