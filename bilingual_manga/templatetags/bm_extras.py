from django import template

register = template.Library()


@register.filter
def get_item(mapping, key):
    """Look up ``mapping[key]`` from a template, trying int and str keys."""
    if mapping is None:
        return []
    if key in mapping:
        return mapping[key]
    try:
        return mapping.get(int(key), mapping.get(str(key), []))
    except (ValueError, TypeError, AttributeError):
        return []
