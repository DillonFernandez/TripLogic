"""Exports the choices travellers agreed to share, for research/train_choices.py.

Usage: python backend/tools/export_choices.py <folder outside the project>
Reads only the shared choices and needs the service account. Delete the export after use, because it
does not follow later withdrawals."""

from hashlib import sha256
import json
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[2]
FIELDS = ("trip", "number", "day", "order", "shown", "picked", "refused")


# Returns one person without the random code, which could lead back to the account.
def person(code, data):
    lists = sorted(data.get("lists", {}).values(), key=lambda item: item["number"])
    return {"person": sha256(f"choices/{code}".encode()).hexdigest()[:32],
            "lists": [{field: item[field] for field in FIELDS} for item in lists],
            "ratings": data.get("ratings", {})}


# Writes the export. A folder inside the project is refused, because the repository is public.
def main(folder):
    folder = folder.resolve()
    if folder.is_relative_to(PROJECT):
        raise SystemExit("Choose a folder outside the project, so the choices cannot reach GitHub.")
    sys.path.insert(0, str(PROJECT / "backend"))
    from app.firebase import firestore_db

    people = [person(item.id, item.to_dict()) for item in firestore_db.collection("sharedChoices").stream()]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "choices.json").write_text(json.dumps(sorted(people, key=lambda one: one["person"])), encoding="ascii")
    print(f"Exported {len(people)} people with {sum(len(one['lists']) for one in people)} lists.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]))
