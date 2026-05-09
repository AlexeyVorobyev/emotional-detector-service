def test_app_package_imports() -> None:
    import app

    assert app.__doc__ == "TextMood Analytics application package."
