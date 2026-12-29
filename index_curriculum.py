"""Build the local curriculum index from approved PDFs listed in the manifest."""
from curriculum import index_approved_books

if __name__ == "__main__":
    result = index_approved_books()
    print(f"Indexed {result['documents']} documents into {result['chunks']} chunks.")
