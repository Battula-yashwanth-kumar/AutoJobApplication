import vertexai
import os 
from dotenv import load_dotenv

load_dotenv()

def init_vertex():
    project = os.getenv("GOOGLE_CLOUD_PROJECT")
    location = os.getenv("GOOGLE_CLOUD_LOCATION")

    print("Project:", project)
    print("Location:", location)

    vertexai.init(
        project=project,
        location=location
    )