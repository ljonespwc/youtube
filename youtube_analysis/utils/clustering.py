from scipy.cluster.hierarchy import linkage, cut_tree
from collections import defaultdict
import numpy as np
import math
from typing import Dict, List, Tuple, Union
from numpy.typing import NDArray

def compute_clusters(
    embeddings: NDArray, 
    all_comments: List[str], 
    n_clusters: int = 3
) -> Tuple[Dict[int, List[str]], NDArray]:
    """
    Compute hierarchical clusters from embeddings.
    
    Args:
        embeddings: Array of embedding vectors
        all_comments: List of comment texts
        n_clusters: Number of clusters to create
    
    Returns:
        Tuple of (groups dictionary, cluster labels array)
    """
    try:
        # Ensure we have valid inputs
        if len(embeddings) != len(all_comments):
            raise ValueError("Number of embeddings must match number of comments")
        if len(embeddings) < n_clusters:
            n_clusters = max(2, len(embeddings) // 2)
            
        # Compute hierarchical clustering
        complete_clustering = linkage(
            embeddings,
            method="complete",
            metric="cosine"
        )
        
        # Get cluster labels
        cluster_labels = cut_tree(
            complete_clustering,
            n_clusters=n_clusters
        ).reshape(-1)
        
        # Group comments by cluster
        groups = defaultdict(list)
        for comment, label in zip(all_comments, cluster_labels):
            groups[int(label)].append(comment)
            
        return groups, cluster_labels
        
    except Exception as e:
        print(f"Error in clustering: {e}")
        # Fallback to single cluster if clustering fails
        return {0: all_comments}, np.zeros(len(all_comments))

def cosine_similarity(
    a: List[float], 
    b: List[float]
) -> float:
    """
    Calculate cosine similarity between two vectors.
    
    Args:
        a: First vector
        b: Second vector
    
    Returns:
        Similarity score between 0 and 1
    """
    try:
        if len(a) != len(b):
            raise ValueError("Vectors must have same length")
            
        a = np.array(a)
        b = np.array(b)
        
        # Use numpy for better performance
        dot_product = np.dot(a, b)
        norm_a = np.linalg.norm(a)
        norm_b = np.linalg.norm(b)
        
        # Handle zero vectors
        if norm_a == 0 or norm_b == 0:
            return 0.0
            
        return float(dot_product / (norm_a * norm_b))
        
    except Exception as e:
        print(f"Error calculating similarity: {e}")
        return 0.0

def calculate_optimal_clusters(comment_count: int) -> int:
    """
    Calculate optimal number of clusters based on comment count.
    
    Args:
        comment_count: Total number of comments
    
    Returns:
        Optimal number of clusters (between 3 and 20)
    
    Rules:
        - Minimum: 3 clusters
        - Maximum: sqrt(n) capped at 20
        - Very small videos (<10 comments): 3 clusters
    """
    if comment_count < 10:
        return 3
        
    if comment_count < 20:
        return max(3, comment_count // 3)
    
    # Calculate sqrt and round to nearest integer
    n_clusters = min(20, max(3, round(math.sqrt(comment_count))))
    return n_clusters