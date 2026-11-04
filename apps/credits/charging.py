"""
Charge-and-refund helpers shared by every AI service.

    with charged(user, 'summarize') as ch:        # deducts first; raises InsufficientCredits if it cannot
        result = do_the_work()
        if result['ok']:
            ch.success()                          # anything else (incl. an exception) refunds automatically

    with job_run(user, 'translate', paid=job.credits_used, units=n) as run:   # two-step jobs: charged earlier
        ...
        run.success()

Fail-safe by design: the refund is the default, success must be declared. Free-period users and superusers
are never refunded (they were never charged). Every LLM call inside the block is linked to the user and the
service through `usage_context`, and capped by the service's limits (see limits.py).
"""
from contextlib import contextmanager

from .usage import usage_context
from .utils import check_and_deduct, get_or_create_credits, refund_service


class InsufficientCredits(Exception):
    """The charge was refused: not enough balance (default), or a spend guard (`code`)."""
    def __init__(self, cost: int, balance: int, code: str = 'insufficient_credits'):
        super().__init__(f'{code}: needs {cost} points, balance {balance}')
        self.cost = cost
        self.balance = balance
        self.code = code


class Run:
    def __init__(self, user, service_key: str, deducted: int, cost: int):
        self.user, self.service_key = user, service_key
        self.deducted = deducted      # points actually taken from the balance (0 for free users)
        self.cost = cost              # the price (what to store as "credits used")
        self._ok = False

    def success(self):
        self._ok = True

    @property
    def ok(self) -> bool:
        return self._ok


def _finish(run: Run, ctx):
    if not run.ok:
        refund_service(run.user, run.service_key, run.deducted)
    ctx.attach_points(run.deducted if run.ok else 0)


@contextmanager
def charged(user, service_key: str, units: int = 1):
    result = check_and_deduct(user, service_key, units)
    if not result['ok']:
        raise InsufficientCredits(result['cost'], result['balance'], result.get('error_code', 'insufficient_credits'))
    paying = not (user.is_superuser or get_or_create_credits(user).is_free_now)
    run = Run(user, service_key, deducted=result['cost'] if paying else 0, cost=result['cost'])
    with usage_context(user, service_key, units) as ctx:
        ctx.paid = run.deducted            # what the customer was charged, for the check against enjaz-docai-api's price
        try:
            yield run
        except BaseException:
            run._ok = False
            _finish(run, ctx)
            raise
        else:
            _finish(run, ctx)


@contextmanager
def job_run(user, service_key: str, paid: int, units: int = 1):
    """For jobs that were charged in an earlier request: `paid` is what was deducted then (0 for free users)."""
    run = Run(user, service_key, deducted=paid, cost=paid)
    with usage_context(user, service_key, units) as ctx:
        ctx.paid = paid
        try:
            yield run
        except BaseException:
            run._ok = False
            _finish(run, ctx)
            raise
        else:
            _finish(run, ctx)
