from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity

model = SentenceTransformer(
    "sentence-transformers/all-MiniLM-L6-v2"
)

requirement = "Open a browser and navigate to a website"

functions = [
    "Don't launch Chrome browser and don't launch navigate to URL",
    "Launch Chrome browser and navigate to URL",
    "Send an email to a recipient",
    "Read an Excel file"
]

query_vector = model.encode(requirement)
function_vectors = model.encode(functions)

scores = cosine_similarity(
    [query_vector],
    function_vectors
)[0]

ranked = sorted(
    zip(functions, scores),
    key=lambda x: x[1],
    reverse=True
)

for function, score in ranked:
    print(function, score)