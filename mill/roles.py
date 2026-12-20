from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect


def role_of(user):
    if not user.is_authenticated:
        return None
    if user.is_superuser:
        return "Manager"
    names = set(user.groups.values_list("name", flat=True))
    for r in ("Manager", "Clerk", "Owner"):
        if r in names:
            return r
    return "Clerk"


def staff_view(fn):
    """Staff app pages: Manager and Clerk. Owners are sent to the owner app."""
    @login_required
    @wraps(fn)
    def inner(request, *args, **kwargs):
        if role_of(request.user) == "Owner":
            return redirect("owner_home")
        return fn(request, *args, **kwargs)
    return inner


def manager_view(fn):
    """Delete, profit, settings, users: Manager only."""
    @login_required
    @wraps(fn)
    def inner(request, *args, **kwargs):
        r = role_of(request.user)
        if r == "Owner":
            return redirect("owner_home")
        if r != "Manager":
            raise PermissionDenied("Only a manager can do this.")
        return fn(request, *args, **kwargs)
    return inner


def owner_view(fn):
    """Owner app: Owner and Manager."""
    @login_required
    @wraps(fn)
    def inner(request, *args, **kwargs):
        if role_of(request.user) not in ("Owner", "Manager"):
            raise PermissionDenied("The owner app is for the owner and managers.")
        return fn(request, *args, **kwargs)
    return inner
