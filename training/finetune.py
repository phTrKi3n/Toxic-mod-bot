"""
training/finetune.py — Fine-tune XLM-RoBERTa on the merged bilingual dataset.
"""

import argparse
import os
import re
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import datasets
import numpy as np
import pandas as pd
from sklearn.metrics import f1_score
from sklearn.model_selection import train_test_split
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session
from transformers import (
    AutoModelForSequenceClassification,
    AutoTokenizer,
    DataCollatorWithPadding,
    Trainer,
    TrainingArguments,
)

from db.models import HardCase, Message, ModelVersion, Server
from inference_service.lexicon import preprocess_text

MODEL_NAME = "xlm-roberta-base"
FEEDBACK_LABELS = {"not_toxic": 0, "toxic": 1}


def load_reviewed_feedback(session: Session, guild_id: str) -> list[tuple[str, int]]:
    rows = session.execute(
        select(Message.content, HardCase.corrected_label)
        .join(HardCase, HardCase.message_id == Message.message_id)
        .join(Server, Message.server_id == Server.server_id)
        .where(
            Server.guild_id == guild_id,
            Server.is_active.is_(True),
            HardCase.status.in_(("labeled", "used_in_training")),
            HardCase.corrected_label.in_(tuple(FEEDBACK_LABELS)),
        )
        .order_by(HardCase.hardcase_id)
    )
    return [(text, FEEDBACK_LABELS[label]) for text, label in rows if text.strip()]


def split_training_data(
    df: pd.DataFrame, feedback: list[tuple[str, int]] | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    train_df, eval_df = train_test_split(
        df, test_size=0.1, stratify=df["label"], random_state=42
    )
    if feedback:
        baseline = {preprocess_text(text).casefold() for text in df["text"]}
        reviewed = pd.DataFrame(
            [(preprocess_text(text), label) for text, label in feedback],
            columns=["text", "label"],
        )
        reviewed["key"] = reviewed["text"].str.casefold()
        reviewed = reviewed[reviewed["key"].ne("") & ~reviewed["key"].isin(baseline)]
        reviewed = reviewed.drop_duplicates(["key", "label"])
        reviewed = reviewed.drop_duplicates("key", keep=False)
        train_df = pd.concat([train_df, reviewed[["text", "label"]]], ignore_index=True)
    return train_df, eval_df


def finetune(
    train_csv: str, output_dir: str, *, feedback_guild_id: str | None = None
) -> None:
    database_url = os.getenv("DATABASE_URL")
    engine = create_engine(database_url) if database_url else None
    feedback = None
    if feedback_guild_id is not None:
        if engine is None:
            raise ValueError("DATABASE_URL is required to use reviewed feedback.")
        with Session(engine) as session:
            feedback = load_reviewed_feedback(session, feedback_guild_id)
        if not feedback:
            raise ValueError("No reviewed feedback found for that active guild.")

    df = pd.read_csv(train_csv)
    train_df, eval_df = split_training_data(df, feedback)
    if feedback is not None:
        added = len(train_df) + len(eval_df) - len(df)
        if added == 0:
            raise ValueError(
                "No distinct, non-conflicting feedback remains for training."
            )
        print(f"Using {added} reviewed samples in the training split.")

    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    model = AutoModelForSequenceClassification.from_pretrained(MODEL_NAME, num_labels=2)

    # 2. Convert thành datasets.Dataset
    train_ds = datasets.Dataset.from_pandas(train_df, preserve_index=False)
    eval_ds = datasets.Dataset.from_pandas(eval_df, preserve_index=False)

    # 3. Tokenize nội bộ
    def tokenize_fn(batch):
        return tokenizer(batch["text"], truncation=True, max_length=128)

    train_ds = train_ds.map(tokenize_fn, batched=True)
    eval_ds = eval_ds.map(tokenize_fn, batched=True)

    # 4. Compute metrics
    def compute_metrics(eval_pred):
        predictions, labels = eval_pred
        preds = np.argmax(predictions, axis=1)
        f1 = f1_score(labels, preds, average="binary")
        return {"f1": float(f1)}

    # 5. TrainingArguments & Trainer
    version_tag = f"xlmr_{datetime.utcnow():%Y%m%d_%H%M%S_%f}"
    model_dir = str(Path(output_dir) / version_tag) if engine else output_dir
    with TemporaryDirectory(prefix="toxicmod-training-") as checkpoints:
        training_args = TrainingArguments(
            output_dir=checkpoints,
            num_train_epochs=3,
            per_device_train_batch_size=16,
            eval_strategy="epoch",
            save_strategy="epoch",
            load_best_model_at_end=True,
            metric_for_best_model="f1",
            report_to="none",
        )

        trainer = Trainer(
            model=model,
            args=training_args,
            train_dataset=train_ds,
            eval_dataset=eval_ds,
            processing_class=tokenizer,
            data_collator=DataCollatorWithPadding(tokenizer),
            compute_metrics=compute_metrics,
        )

        trainer.train()
        eval_f1 = trainer.evaluate()["eval_f1"]
        trainer.save_model(model_dir)

    # 6. Ghi ModelVersion mới vào DB
    if engine is not None:
        with Session(engine) as session:
            session.execute(update(ModelVersion).values(is_current=False))
            new_version = ModelVersion(
                version_tag=version_tag,
                trained_at=datetime.utcnow(),
                training_set_size=len(train_df),
                f1_score=eval_f1,
                is_current=True,
            )
            session.add(new_version)
            session.commit()
    print(f"Saved model to {model_dir} (validation F1={eval_f1:.4f}).")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feedback-guild-id", metavar="GUILD_ID")
    parser.add_argument(
        "--discord-training-approved",
        action="store_true",
        help="Confirm express permission from Discord to train on this guild's messages.",
    )
    args = parser.parse_args(argv)
    if args.feedback_guild_id is not None:
        if not re.fullmatch(r"[1-9][0-9]{0,19}", args.feedback_guild_id):
            parser.error("Provide a valid Discord guild ID.")
        if not args.discord_training_approved:
            parser.error(
                "Discord's express permission is required to use guild feedback."
            )
    elif args.discord_training_approved:
        parser.error("--discord-training-approved requires --feedback-guild-id.")

    try:
        finetune(
            "data/merged_train.csv",
            "models/xlmr-finetuned",
            feedback_guild_id=args.feedback_guild_id,
        )
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
