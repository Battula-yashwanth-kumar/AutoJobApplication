from langchain_community.document_loaders import PyPDFLoader

def load_resume(file_path):
    loader = PyPDFLoader(file_path)
    documents= loader.load()
    return documents
