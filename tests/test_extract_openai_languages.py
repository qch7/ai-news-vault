from ai_news_vault.languages import code_from_url, strip_locale_path


def test_strip_locale_path_keeps_query_and_fragment() -> None:
    source = "https://openai.com/zh-Hans-CN/news/?tag=research#latest"

    assert strip_locale_path(source) == "https://openai.com/news/?tag=research#latest"


def test_code_from_url_reads_locale_prefix() -> None:
    assert code_from_url("https://openai.com/fr-FR/news/") == "fr-FR"
    assert code_from_url("https://openai.com/news/") == "en"
