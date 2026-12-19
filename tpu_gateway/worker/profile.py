"""Create an offline-verifiable manifest for a public, flat Hugging Face model."""
import argparse
import json
import urllib.request


def profile(repo: str, revision: str) -> dict:
    url = f"https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true"
    with urllib.request.urlopen(url, timeout=30) as response:
        model = json.load(response)
    files = {}
    for entry in model["siblings"]:
        name = entry["rfilename"]
        if "/" not in name and name.endswith((".json", ".jinja", ".txt", ".safetensors", ".model")):
            files[name] = [entry["size"], entry.get("lfs", {}).get("sha256", entry["blobId"])]
    return {"repo": repo, "revision": model["sha"], "tensor_parallel_size": 4,
            "max_model_len": 2048, "files": files}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("alias")
    parser.add_argument("repo")
    parser.add_argument("--revision", default="main")
    args = parser.parse_args()
    print(json.dumps({args.alias: profile(args.repo, args.revision)}, indent=2))
