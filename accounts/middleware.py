def remember_language(get_response):
    """Store the language a logged-in user browses in (switched with set_language, or picked at login), so the
    e-mails other people trigger reach them in it. One UPDATE, only when it changed."""

    def middleware(request):
        user = request.user
        if user.is_authenticated and user.language != request.LANGUAGE_CODE:
            user.__class__.objects.filter(pk=user.pk).update(language=request.LANGUAGE_CODE)
            user.language = request.LANGUAGE_CODE
        return get_response(request)

    return middleware
