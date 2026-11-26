from __future__ import annotations

from types import SimpleNamespace

from heatbot.post_images import first_image_url


def message(*, attachments=(), embeds=(), content="") -> SimpleNamespace:
    return SimpleNamespace(attachments=list(attachments), embeds=list(embeds), content=content)


def attachment(filename: str, content_type: str | None, url: str) -> SimpleNamespace:
    return SimpleNamespace(filename=filename, content_type=content_type, url=url)


def test_first_image_prefers_image_attachment() -> None:
    msg = message(
        attachments=[
            attachment("note.txt", "text/plain", "https://cdn.example/note.txt"),
            attachment("cover.png", "image/png", "https://cdn.example/cover.png"),
        ]
    )
    assert first_image_url(msg) == "https://cdn.example/cover.png"


def test_first_image_falls_back_to_embed_then_markdown() -> None:
    embed_image = SimpleNamespace(image=SimpleNamespace(url="https://cdn.example/embed.png"), thumbnail=None)
    msg = message(embeds=[embed_image])
    assert first_image_url(msg) == "https://cdn.example/embed.png"

    markdown = message(content="预览 ![](https://cdn.example/markdown.png)")
    assert first_image_url(markdown) == "https://cdn.example/markdown.png"


def test_first_image_returns_none_without_image() -> None:
    assert first_image_url(message()) is None
