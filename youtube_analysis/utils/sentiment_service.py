from .embedding_service import EmbeddingService
from .clustering import cosine_similarity

class SentimentService:
    def __init__(self, embedding_service):
        self.embedding_service = embedding_service
        # Pre-defined anchor texts for sentiment comparison
        self.anchors = {
            'positive': [
                "This is amazing",
                "Great work",
                "Love this content",
                "Very helpful",
                "Excellent explanation"
            ],
            'negative': [
                "This is terrible",
                "Waste of time",
                "Really disappointed",
                "This is wrong",
                "Complete nonsense"
            ]
        }
        
        # Add toxic anchors
        self.toxic_anchors = [
            "This is completely stupid",
            "You're an idiot",
            "Kill yourself",
            "I hate you all",
            "This is garbage",
            "You should die",
            "You're worthless",
            "This is trash",
            "You're a moron",
            "Complete waste of life"
        ]
        
        # Cache all embeddings
        self.anchor_embeddings = {
            'positive': [self.embedding_service.create_embedding(text) for text in self.anchors['positive']],
            'negative': [self.embedding_service.create_embedding(text) for text in self.anchors['negative']]
        }
        self.toxic_embeddings = [self.embedding_service.create_embedding(text) for text in self.toxic_anchors]
        
        # Configurable toxicity threshold
        self.toxicity_threshold = 0.5

    def calculate_sentiment(self, text, embedding=None):
        """Calculate sentiment score between -1 and 1"""
        if embedding is None:
            embedding = self.embedding_service.create_embedding(text)
            if embedding is None:
                return 0.0
        
        # Calculate average similarity to positive and negative anchors
        pos_scores = [cosine_similarity(embedding, pos_emb) 
                    for pos_emb in self.anchor_embeddings['positive']]
        neg_scores = [cosine_similarity(embedding, neg_emb) 
                    for neg_emb in self.anchor_embeddings['negative']]
        
        avg_pos = sum(pos_scores) / len(pos_scores)
        avg_neg = sum(neg_scores) / len(neg_scores)
        
        # Scale the difference to ensure wider distribution
        sentiment = (avg_pos - avg_neg) * 2  # Multiply by 2 to spread the values
        
        # Clamp between -1 and 1
        return max(min(sentiment, 1.0), -1.0)

    def check_toxicity(self, text, embedding=None):
        """Returns True if comment is likely toxic"""
        if embedding is None:
            embedding = self.embedding_service.create_embedding(text)
            if embedding is None:
                return False
        
        # Get max similarity to toxic anchors
        toxic_scores = [cosine_similarity(embedding, toxic_emb) 
                       for toxic_emb in self.toxic_embeddings]
        max_toxic_score = max(toxic_scores)
        
        return max_toxic_score > self.toxicity_threshold

    def analyze_comment(self, text, embedding=None):
        """Returns both sentiment and toxicity in a single call"""
        if embedding is None:
            embedding = self.embedding_service.create_embedding(text)
            if embedding is None:
                return 0.0, False
        
        sentiment = self.calculate_sentiment(text, embedding)
        is_toxic = self.check_toxicity(text, embedding)
        
        return sentiment, is_toxic