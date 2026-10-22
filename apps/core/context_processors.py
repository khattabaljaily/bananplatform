from .retention import retention_days


def retention(request):
    """How long uploaded documents are kept, for the privacy notes on history pages."""
    return {'retention_days': retention_days()}
