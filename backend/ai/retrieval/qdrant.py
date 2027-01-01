"""A thin client for Qdrant. One collection holds both indexes: vectors for meaning, and BM25 term weights
for exact words. Points carry only ids; the text stays in PostgreSQL."""

from .client import _Service

MEANING, WORDS = "meaning", "words"


def _versions(ids) -> dict:
    return {"key": "version", "match": {"any": list(ids)}}


class QdrantClient(_Service):
    label = "The vector database"

    def version(self) -> str:
        return self._json("GET", "/")["version"]

    def ensure_collection(self, name: str, dimensions: int):
        if self._json("GET", f"/collections/{name}/exists")["result"]["exists"]:
            return
        body = {
            "vectors": {MEANING: {"size": dimensions, "distance": "Cosine"}},
            # Qdrant multiplies each term weight by how rare the term is, which completes BM25.
            "sparse_vectors": {WORDS: {"modifier": "idf"}},
        }
        # A second worker can create it in the same moment, which answers 409.
        try:
            self._json("PUT", f"/collections/{name}", json=body)
        except Exception:
            if not self._json("GET", f"/collections/{name}/exists")["result"]["exists"]:
                raise
        for field in ("version", "document"):
            self._json(
                "PUT",
                f"/collections/{name}/index?wait=true",
                json={"field_name": field, "field_schema": "integer"},
            )

    def drop_collection(self, name: str):
        self.request("DELETE", f"/collections/{name}")

    def collections(self) -> list[str]:
        return [item["name"] for item in self._json("GET", "/collections")["result"]["collections"]]

    def count(self, name: str) -> int | None:
        """Points in a collection, or None when it does not exist yet."""
        response = self.request("POST", f"/collections/{name}/points/count", json={"exact": True})
        return None if response.status_code == 404 else response.json()["result"]["count"]

    def upsert(self, name: str, points: list[dict]):
        """Each point: id, document, version, vector, and words as {term id: weight}."""
        body = [
            {
                "id": point["id"],
                "payload": {"document": point["document"], "version": point["version"]},
                "vector": {
                    MEANING: point["vector"],
                    WORDS: {"indices": list(point["words"]), "values": list(point["words"].values())},
                },
            }
            for point in points
        ]
        self._json("PUT", f"/collections/{name}/points?wait=true", json={"points": body})

    def delete_documents(self, name: str, documents: list[int], *, keep: list[int] = ()):
        """Removes every point of these documents, except the ids in `keep`."""
        condition = {"must": [{"key": "document", "match": {"any": list(documents)}}]}
        if keep:
            condition["must_not"] = [{"has_id": list(keep)}]
        self.request("POST", f"/collections/{name}/points/delete?wait=true", json={"filter": condition})

    def search(
        self, name: str, searches: list[tuple[str, object, list[int]]], limit: int
    ) -> list[list[tuple[int, float]]]:
        """Runs several searches at once. Each is (index, query, allowed version ids), where the query is a
        vector or {term id: weight}. Returns (point id, score), best first, for each."""
        body = []
        for using, query, versions in searches:
            if using == WORDS:
                query = {"indices": list(query), "values": list(query.values())}
            body.append(
                {
                    "query": query,
                    "using": using,
                    "limit": limit,
                    "filter": {"must": [_versions(versions)]},
                }
            )
        response = self.request("POST", f"/collections/{name}/points/query/batch", json={"searches": body})
        if response.status_code == 404:  # nothing has been indexed yet
            return [[] for _ in searches]
        return [
            [(point["id"], point["score"]) for point in item["points"]] for item in response.json()["result"]
        ]

    def similar_documents(
        self, name: str, examples: list[int], versions: list[int], limit: int
    ) -> list[tuple[int, float]]:
        """Documents whose passages resemble the example passages, with the similarity of the closest."""
        response = self.request(
            "POST",
            f"/collections/{name}/points/query/groups",
            json={
                "query": {"recommend": {"positive": examples, "strategy": "average_vector"}},
                "using": MEANING,
                "group_by": "document",
                "group_size": 1,
                "limit": limit,
                "filter": {"must": [_versions(versions)]},
            },
        )
        if response.status_code == 404:
            return []
        return [(item["id"], item["hits"][0]["score"]) for item in response.json()["result"]["groups"]]
