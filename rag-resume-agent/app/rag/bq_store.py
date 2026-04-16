from google.cloud import bigquery
import uuid

client = bigquery.Client()
TABLE_ID = "rag-resume-agent.rag_dataset.resume_vectors"

def insert_embeddings(chunks, embeddings):
    rows = []
    
    for chunk in chunks:
        vector = embeddings.embed_query(chunk.page_content)
        
        rows.append({
            "ID": str(uuid.uuid4()),  # Changed to 'ID' to match image
            "content": chunk.page_content,
            "embeddings": vector  # Changed from 'embedding' to 'embeddings'
        })
        
    errors = client.insert_rows_json(TABLE_ID, rows)
    if errors:
       print(f"Encountered errors while inserting rows: {errors}")
    else:
       print("Successfully inserted rows into BigQuery.")
        
        
def search_similar(query, embeddings, top_k=3):
    query_vector = embeddings.embed_query(query)
    
    # Use 'embeddings' to match your BigQuery column name
    sql = f"""
    SELECT content FROM `{TABLE_ID}`
    ORDER BY ML.DISTANCE(embeddings, {query_vector}, 'COSINE')
    LIMIT {top_k}
    """
    
    results = client.query(sql).result()
    return [row["content"] for row in results]    


def delete_all_embeddings():
    """Delete all rows from the resume_vectors BigQuery table."""
    try:
        query = f"DELETE from `{TABLE_ID}` where TRUE"
        client.query(query).result()
        return {"status": "success","message": "All resume embeddings deleted from BigQuery."}
    except Exception as e:
        return {"status": "error","message": str(e)}