from scipy.cluster.hierarchy import linkage, cut_tree
from collections import defaultdict
import numpy as np
import math
from typing import Dict, List, Tuple, Union
from numpy.typing import NDArray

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