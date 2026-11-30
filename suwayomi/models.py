from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Source:
    id: str
    name: str
    lang: str
    display_name: str
    supports_latest: bool = False

    @classmethod
    def from_dict(cls, d: dict) -> Source:
        return cls(
            id=str(d["id"]),
            name=d["name"],
            lang=d.get("lang", ""),
            display_name=d.get("displayName", d.get("name", "")),
            supports_latest=d.get("supportsLatest", False),
        )


@dataclass
class Manga:
    id: int
    source_id: int
    url: str
    title: str
    status: str = "UNKNOWN"
    thumbnail_url: str | None = None
    in_library: bool = False
    author: str | None = None
    artist: str | None = None
    description: str | None = None
    genre: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> Manga:
        return cls(
            id=int(d["id"]),
            source_id=int(d.get("sourceId", 0)),
            url=d.get("url", ""),
            title=d.get("title", ""),
            status=d.get("status", "UNKNOWN"),
            thumbnail_url=d.get("thumbnailUrl"),
            in_library=d.get("inLibrary", False),
            author=d.get("author"),
            artist=d.get("artist"),
            description=d.get("description"),
            genre=d.get("genre", []) or [],
        )


@dataclass
class Chapter:
    id: int
    url: str
    name: str
    chapter_number: float
    upload_date: int = 0
    is_downloaded: bool = False
    source_order: int = 0
    manga_id: int = 0
    page_count: int = 0
    scanlator: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> Chapter:
        return cls(
            id=int(d["id"]),
            url=d.get("url", ""),
            name=d.get("name", ""),
            chapter_number=float(d.get("chapterNumber", 0.0)),
            upload_date=int(d.get("uploadDate", 0)),
            is_downloaded=d.get("isDownloaded", False),
            source_order=int(d.get("sourceOrder", 0)),
            manga_id=int(d.get("mangaId", 0)),
            page_count=int(d.get("pageCount", 0)),
            scanlator=(d.get("scanlator") or "").strip(),
        )


@dataclass
class SearchResult:
    mangas: list[Manga] = field(default_factory=list)
    has_next_page: bool = False

    @classmethod
    def from_dict(cls, d: dict) -> SearchResult:
        mangas = [Manga.from_dict(m) for m in d.get("mangas", [])]
        return cls(mangas=mangas, has_next_page=d.get("hasNextPage", False))
