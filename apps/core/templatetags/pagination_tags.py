from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def querystring_replace(context, **kwargs):
    """Return URL-encoded querystring preserving existing GET params with overrides."""
    request = context.get("request")
    if request is None:
        return ""
    params = request.GET.copy()
    for key, value in kwargs.items():
        if value is None or value == "":
            params.pop(key, None)
        else:
            params[key] = str(value)
    return params.urlencode()


@register.simple_tag
def elided_page_range(page_obj, on_each_side=1, on_ends=1):
    """Return compact elided page range (e.g. [1, '…', 4, 5, 6, '…', 27])."""
    if not page_obj:
        return []
    return list(
        page_obj.paginator.get_elided_page_range(
            number=page_obj.number,
            on_each_side=on_each_side,
            on_ends=on_ends,
        )
    )
