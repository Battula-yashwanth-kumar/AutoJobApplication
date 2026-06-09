from google.cloud import bigquery
import uuid

TABLE_ID = "rag-resume-agent.rag_dataset.resume_vectors"


def _get_client():
    try:
        return bigquery.Client()
    except Exception as e:
        print(f"[BQStore] BigQuery unavailable: {e}")
        return None


def insert_embeddings(chunks, embeddings):
    client = _get_client()
    if client is None:
        return
    rows = []
    for chunk in chunks:
        vector = embeddings.embed_query(chunk.page_content)
        rows.append({
            "ID": str(uuid.uuid4()),
            "content": chunk.page_content,
            "embeddings": vector,
        })
    errors = client.insert_rows_json(TABLE_ID, rows)
    if errors:
        print(f"Encountered errors while inserting rows: {errors}")
    else:
        print("Successfully inserted rows into BigQuery.")


def search_similar(query, embeddings, top_k=3):
    client = _get_client()
    if client is None:
        return []
    query_vector = embeddings.embed_query(query)
    sql = f"""
    SELECT content FROM `{TABLE_ID}`
    ORDER BY ML.DISTANCE(embeddings, {query_vector}, 'COSINE')
    LIMIT {top_k}
    """
    try:
        results = client.query(sql).result()
        return [row["content"] for row in results]
    except Exception as e:
        print(f"[BQStore] search_similar failed: {e}")
        return []


def delete_all_embeddings():
    client = _get_client()
    if client is None:
        return {"status": "error", "message": "BigQuery unavailable"}
    try:
        client.query(f"DELETE from `{TABLE_ID}` where TRUE").result()
        return {"status": "success", "message": "All resume embeddings deleted from BigQuery."}
    except Exception as e:
        return {"status": "error", "message": str(e)}
