from pathlib import Path

# Folder containing hospital documents
DATA_FOLDER = Path(__file__).parent / "data" / "raw"
documents = []

# Read supported plain-text knowledge documents.
for file_path in sorted(DATA_FOLDER.iterdir(), key=lambda item: item.name.casefold()):
    if not file_path.is_file() or file_path.suffix.lower() not in {".txt", ".md"}:
        continue
    with open(file_path, "r", encoding="utf-8-sig") as file:
        content = file.read()
    documents.append({
        "filename": file_path.name,
        "content": content
    })

# Display extracted documents when this script is run directly
if __name__ == "__main__":
    print("Total documents loaded:", len(documents))
    for document in documents:
        print("\n" + "=" * 50)
        print("Filename:", document["filename"])
        print("Content:")
        print(document["content"])
