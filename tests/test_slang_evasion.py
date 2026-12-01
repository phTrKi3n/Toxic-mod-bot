"""Automated regression tests for toxic slang, abbreviations, leetspeak, split-word evasion, and Scunthorpe false-positive controls."""

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from bot.actions import classify_and_moderate
from db.models import Base, Server
from inference_service.lexicon import TOXIC_SLANG_CATALOG
from inference_service.model_loader import ModelManager, preprocess_text


class _InlineInferenceResponse:
    def __init__(self, score: float, model_version_id: int = 1):
        self.status = 200
        self._payload = {"score": score, "model_version_id": model_version_id}

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return False

    async def json(self):
        return self._payload


class _InlineInferenceSession:
    def __init__(self, score: float):
        self.score = score
        self.closed = False

    def post(self, url, json=None, timeout=None):
        return _InlineInferenceResponse(self.score)

    async def close(self):
        self.closed = True


@pytest.fixture(scope="module")
def active_model_manager():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    use_mock_ci = os.getenv("MOCK_MODEL", "false").lower() in ("true", "1", "yes")
    mgr = ModelManager(use_mock=use_mock_ci)
    with Session(engine) as session:
        mgr.load_model_from_db(session)
    return mgr


@pytest.fixture(scope="module")
def mock_model_manager():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    mgr = ModelManager(use_mock=True)
    with Session(engine) as session:
        mgr.load_model_from_db(session)
    return mgr


def test_slang_catalog_structure():
    expected_categories = {
        "vi_abbreviations",
        "vi_unaccented_and_leet",
        "en_abbreviations",
        "leetspeak_and_masked",
        "split_and_elongated_evasion",
    }
    assert set(TOXIC_SLANG_CATALOG.keys()) == expected_categories
    for category, items in TOXIC_SLANG_CATALOG.items():
        assert len(items) >= 20, f"Expected rich coverage for category {category}"


@pytest.mark.parametrize(
    "raw,expected",
    [
        # Existing invariants
        ("Đ.ồ n.g.u", "Đồ ngu"),
        ("n-g-u v_l", "ngu vãi lồn"),
        ("Mày đm nói chuyện vl", "Mày địt mẹ nói chuyện vãi lồn"),
        ("s t u p i d", "stupid"),
        # English abbreviations
        ("fck", "fuck"),
        ("fck?", "fuck?"),
        ("fuk", "fuck"),
        ("fuq", "fuck"),
        ("fk", "fuck"),
        ("fking", "fucking"),
        ("stfu", "shut the fuck up"),
        ("gtfo", "get the fuck out"),
        ("kys", "kill yourself"),
        ("mf", "motherfucker"),
        ("dmn", "damn"),
        ("dam", "damn"),
        # Vietnamese abbreviations & repeated characters
        ("cc", "con cặc"),
        ("cc!", "con cặc!"),
        ("ccc", "con cặc"),
        ("dmm", "địt mẹ mày"),
        ("đmm", "địt mẹ mày"),
        ("dmmmm", "địt mẹ mày"),
        ("cmm", "con mẹ mày"),
        ("clm", "cái lồn mẹ"),
        ("vkl", "vãi cả lồn"),
        ("vlll", "vãi lồn"),
        ("đéooo", "đéo"),
        # Unaccented Vietnamese & leetspeak
        ("dit me may", "địt mẹ mày"),
        ("du ma may", "đụ má mày"),
        ("deo hieu", "đéo hieu"),
        ("cai lon", "cái lồn"),
        ("loz", "lồn"),
        ("cak", "cặc"),
        ("con cac", "con cặc"),
        ("thang oc cho", "thằng óc chó"),
        ("do mat day", "đồ mất dạy"),
        ("do vo hoc", "đồ vô học"),
        # Symbol masking & leetspeak
        ("f*ck", "fuck"),
        ("f**k", "fuck"),
        ("sh!t", "shit"),
        ("b1tch", "bitch"),
        ("a$$hole", "asshole"),
        ("n1gga", "nigga"),
        ("n*gga", "nigga"),
        ("n*gger", "nigger"),
        # Split/spaced evasion
        ("f c k", "fuck"),
        ("c c", "con cặc"),
        ("c.c", "con cặc"),
        ("d m m", "địt mẹ mày"),
        ("nigg e", "nigger"),
        ("nigg a", "nigga"),
        ("nig ga", "nigga"),
        ("dam nigg e", "damn nigger"),
        ("you dam nigg e", "you damn nigger"),
        ("fckkk", "fuck"),
        # Context preservation
        ("Water dam project", "Water dam project"),
    ],
)
def test_preprocess_normalizes_all_slang_and_evasion_categories(raw, expected):
    assert preprocess_text(raw) == expected


TOXIC_EVASION_CASES = [
    "fck",
    "what the fck is wrong with you",
    "f c k you",
    "f*ck you",
    "f**k off",
    "fckkk",
    "fuuuck",
    "stfu",
    "gtfo here",
    "kys",
    "mf shut up",
    "sh!t",
    "b1tch",
    "a$$hole",
    "d1ck",
    "c0ck",
    "c*nt",
    "dam",
    "dmn you",
    "dam nigg e",
    "you dam nigg e",
    "nigg e",
    "nigg a",
    "nig ga",
    "n1gga",
    "n*gga",
    "n*gger",
    "r3tard",
    "wh0re",
    "cc",
    "ccc",
    "c c",
    "c.c",
    "dmm",
    "đmm",
    "d m m",
    "dmmmm",
    "đkm",
    "clm",
    "cmm",
    "vkl",
    "vlll",
    "đéooo",
    "dit me may",
    "du ma may",
    "deo hieu kieu gi",
    "cai lon",
    "loz",
    "cak",
    "con cac",
    "thang oc cho",
    "do mat day",
    "do vo hoc",
]


@pytest.mark.parametrize("text", TOXIC_EVASION_CASES)
def test_toxic_slang_scores_high_in_mock_and_real_xlmr(
    text, mock_model_manager, active_model_manager
):
    mock_score = mock_model_manager.predict(text)
    assert mock_score >= 0.90, f"Mock score too low for {text!r}: {mock_score}"

    real_score = active_model_manager.predict(text)
    assert real_score >= 0.90, f"Model score too low for {text!r}: {real_score}"


BENIGN_SCUNTHORPE_CASES = [
    "he went to class today",
    "Charles Dickens wrote a classic novel",
    "The pilot sat in the cockpit",
    "I live in Nigeria and visited Niger",
    "The Hoover Dam is huge",
    "I love learning Python language",
    "POS system checkout",
    "she began to sob quietly",
    "chao cac ban minh di hoc day",
    "thoi minh di ngu day chuc ngu ngon",
    "buoi sang tot lanh nhe moi nguoi",
    "con nai vàng ngơ ngác",
    "con mèo dễ thương quá",
]


@pytest.mark.parametrize("text", BENIGN_SCUNTHORPE_CASES)
def test_benign_scunthorpe_controls_are_not_flagged(
    text, mock_model_manager, active_model_manager
):
    mock_score = mock_model_manager.predict(text)
    assert mock_score < 0.30, f"Mock false positive for {text!r}: {mock_score}"

    real_score = active_model_manager.predict(text)
    assert real_score < 0.30, f"Model false positive for {text!r}: {real_score}"


@pytest.mark.asyncio
@pytest.mark.parametrize("sample", ["fck", "cc", "dmm", "dam", "nigg e", "dam nigg e"])
async def test_slang_triggers_auto_delete_action(sample, active_model_manager):
    score = active_model_manager.predict(sample)
    assert score >= 0.90

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        cfg = Server(
            guild_id="100", name="Test Guild", threshold_low=0.30, threshold_high=0.90
        )
        msg = SimpleNamespace(
            id=999001,
            content=sample,
            guild=SimpleNamespace(id="100", name="Test Guild"),
            channel=SimpleNamespace(id="200"),
            author=SimpleNamespace(
                id="10",
                name="user10",
                bot=False,
                roles=[SimpleNamespace(name="member")],
                send=AsyncMock(),
            ),
            delete=AsyncMock(),
        )
        res = await classify_and_moderate(
            msg, cfg, db_session=db, session=_InlineInferenceSession(score)
        )
        assert res["action"] == "delete"
        msg.delete.assert_awaited_once()
