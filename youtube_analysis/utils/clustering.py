from scipy.cluster.hierarchy import linkage, cut_tree
from collections import defaultdict
import numpy as np
import math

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

def calculate_optimal_clusters(comment_count):
    """
    Calculate optimal number of clusters based on comment count.
    Minimum: 3 clusters
    Maximum: sqrt(n) capped at 20
    """
    if comment_count < 10:  # Very small videos
        return 3
    
    # Calculate sqrt and round to nearest integer
    n_clusters = min(20, max(3, round(math.sqrt(comment_count))))
    return n_clusters