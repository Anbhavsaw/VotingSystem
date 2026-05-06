from django.shortcuts import redirect
from functools import wraps


def _has_supervisor_profile(user):
    return user.is_authenticated and hasattr(user, 'supervisor_profile')


def _is_administrator(user):
    return _has_supervisor_profile(user) and user.supervisor_profile.role == 'administrator'


def supervisor_or_admin_required(view_func):
    """
    Decorator to check if user is a supervisor or administrator
    """
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('core:login')
        
        # Check if user has supervisor profile with correct role
        if _has_supervisor_profile(request.user):
            return view_func(request, *args, **kwargs)
        
        return redirect('core:login')
    return wrapper


def administrator_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not _is_administrator(request.user):
            return redirect('core:dashboard')
        return view_func(request, *args, **kwargs)

    return wrapper
