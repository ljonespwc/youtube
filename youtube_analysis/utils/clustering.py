from scipy.cluster.hierarchy import linkage, cut_tree
from collections import defaultdict
import numpy as np

def compute_clusters(embeddings, all_comments, n_clusters=3):
    complete_clustering = linkage(embeddings, 
        method="complete", metric="cosine")
    cluster_labels = cut_tree(complete_clustering, 
        n_clusters=n_clusters).reshape(-1, )

    groups = defaultdict(list)
    for id, label in zip(all_comments, cluster_labels):
        groups[label].append(id)
    return groups, cluster_labels

def cosine_similarity(a, b):
    dot_product = sum(x * y for x, y in zip(a, b))
    magnitude_a = sum(x * x for x in a) ** 0.5
    magnitude_b = sum(x * x for x in b) ** 0.5
    return dot_product / (magnitude_a * magnitude_b)