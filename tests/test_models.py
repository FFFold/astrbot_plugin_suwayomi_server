from suwayomi.models import Source, Manga, Chapter, SearchResult


def test_source_from_dict():
    data = {"id": 123, "name": "mangadex", "lang": "en", "displayName": "MangaDex", "supportsLatest": True}
    src = Source.from_dict(data)
    assert src.id == "123"
    assert src.name == "mangadex"
    assert src.display_name == "MangaDex"
    assert src.lang == "en"
    assert src.supports_latest is True


def test_manga_from_dict():
    data = {
        "id": 42,
        "sourceId": 123,
        "url": "/manga/42",
        "title": "One Piece",
        "status": "ONGOING",
        "thumbnailUrl": "https://example.com/thumb.jpg",
        "inLibrary": True,
        "author": "Oda",
        "artist": "Oda",
        "description": "Pirate manga",
        "genre": ["Action", "Adventure"],
    }
    manga = Manga.from_dict(data)
    assert manga.id == 42
    assert manga.title == "One Piece"
    assert manga.status == "ONGOING"
    assert manga.in_library is True
    assert manga.author == "Oda"
    assert manga.genre == ["Action", "Adventure"]


def test_chapter_from_dict():
    data = {
        "id": 101,
        "url": "/chapter/101",
        "name": "Chapter 1",
        "chapterNumber": 1.0,
        "uploadDate": 1700000000,
        "isDownloaded": True,
        "sourceOrder": 1,
        "mangaId": 42,
    }
    ch = Chapter.from_dict(data)
    assert ch.id == 101
    assert ch.name == "Chapter 1"
    assert ch.chapter_number == 1.0
    assert ch.is_downloaded is True


def test_search_result_from_dict():
    data = {
        "mangas": [
            {"id": 1, "title": "A", "url": "/a", "sourceId": 10, "status": "ONGOING"},
            {"id": 2, "title": "B", "url": "/b", "sourceId": 10, "status": "COMPLETED"},
        ],
        "hasNextPage": True,
    }
    sr = SearchResult.from_dict(data)
    assert len(sr.mangas) == 2
    assert sr.has_next_page is True
    assert sr.mangas[0].title == "A"


def test_search_result_empty():
    sr = SearchResult.from_dict({})
    assert sr.mangas == []
    assert sr.has_next_page is False


def test_manga_minimal_fields():
    data = {"id": 1, "title": "Test"}
    manga = Manga.from_dict(data)
    assert manga.id == 1
    assert manga.title == "Test"
    assert manga.source_id == 0
    assert manga.status == "UNKNOWN"
    assert manga.genre == []
    assert manga.in_library is False


def test_manga_none_genre():
    data = {"id": 1, "title": "Test", "genre": None}
    manga = Manga.from_dict(data)
    assert manga.genre == []


def test_chapter_minimal_fields():
    data = {"id": 1}
    ch = Chapter.from_dict(data)
    assert ch.id == 1
    assert ch.name == ""
    assert ch.chapter_number == 0.0


def test_chapter_from_dict_reads_scanlator():
    ch = Chapter.from_dict({
        "id": "7", "url": "", "name": "第1话", "chapterNumber": "1",
        "scanlator": " 连载 ", "sourceOrder": 3,
    })
    assert ch.scanlator == "连载"


def test_chapter_from_dict_scanlator_defaults_to_empty():
    ch = Chapter.from_dict({"id": "7", "chapterNumber": "1"})
    assert ch.scanlator == ""


def test_source_minimal_fields():
    data = {"id": 1, "name": "src"}
    src = Source.from_dict(data)
    assert src.id == "1"
    assert src.name == "src"
    assert src.display_name == "src"  # falls back to name
    assert src.lang == ""
