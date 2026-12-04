from unittest.mock import Mock

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from db.models import Base, HardCase, Message, Server, User
from training import finetune


def test_feedback_reads_only_reviewed_messages_from_requested_guild():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(User(user_id=1, discord_id="100", username="reviewer", role="mod"))
        db.add_all(
            [
                Server(server_id=1, guild_id="101", name="Target"),
                Server(server_id=2, guild_id="102", name="Other"),
                Server(server_id=3, guild_id="103", name="Inactive", is_active=False),
            ]
        )
        db.flush()
        cases = [
            (1, 1, "fresh review", "labeled", "toxic"),
            (2, 1, "previous training", "used_in_training", "not_toxic"),
            (3, 1, "pending review", "pending", None),
            (4, 2, "other guild", "labeled", "toxic"),
            (5, 3, "inactive guild", "labeled", "toxic"),
            (6, 1, " ", "labeled", "toxic"),
        ]
        for case_id, server_id, text, status, label in cases:
            db.add(
                Message(
                    message_id=case_id, server_id=server_id, user_id=1, content=text
                )
            )
            db.flush()
            db.add(
                HardCase(
                    hardcase_id=case_id,
                    message_id=case_id,
                    original_score=0.60,
                    status=status,
                    corrected_label=label,
                )
            )
        db.commit()

        assert finetune.load_reviewed_feedback(db, "101") == [
            ("fresh review", 1),
            ("previous training", 0),
        ]
        assert finetune.load_reviewed_feedback(db, "103") == []


def test_feedback_stays_out_of_validation_and_is_deduplicated():
    base = pd.DataFrame(
        {"text": [f"baseline sample {i}" for i in range(20)], "label": [0, 1] * 10}
    )
    train, validation = finetune.split_training_data(base)
    holdout = validation.iloc[0]["text"].upper()
    train_feedback, validation_feedback = finetune.split_training_data(
        base,
        [
            (holdout, 0),
            ("new reviewed sample", 1),
            ("New reviewed sample", 1),
            ("ambiguous case", 0),
            ("Ambiguous case", 1),
        ],
    )
    pd.testing.assert_frame_equal(validation, validation_feedback)
    assert len(train_feedback) == len(train) + 1
    assert train_feedback.iloc[-1].to_dict() == {
        "text": "new reviewed sample",
        "label": 1,
    }


def test_cli_requires_explicit_discord_permission_before_using_feedback(monkeypatch):
    train = Mock()
    monkeypatch.setattr(finetune, "finetune", train)
    with pytest.raises(SystemExit) as exc:
        finetune.main(["--feedback-guild-id", "101"])
    assert exc.value.code == 2
    train.assert_not_called()
