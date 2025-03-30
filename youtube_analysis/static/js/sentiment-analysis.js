// Add sentiment summary function
async function updateSentimentSummary() {
    const summaryDiv = document.querySelector('.sentiment-summary');

    try {
        // Ensure we have valid snapshot ID
        if (!state.currentSnapshotId) {
            console.warn('No snapshot ID available for sentiment analysis');
            summaryDiv.innerHTML = `<div class="alert alert-warning">Please reload the page to view sentiment analysis</div>`;
            return;
        }

        const response = await fetch(`/get_sentiment_summary/${state.currentVideoId}?snapshot_id=${state.currentSnapshotId}`);
        const data = await response.json();

        if (!response.ok) throw new Error(data.error || 'Failed to fetch sentiment');

        // Calculate percentages
        const total = data.total;
        const posPercent = ((data.positive / total) * 100).toFixed(1);
        const negPercent = ((data.negative / total) * 100).toFixed(1);
        const neuPercent = ((data.neutral / total) * 100).toFixed(1);
        const toxicPercent = ((data.toxic / total) * 100).toFixed(1);

        summaryDiv.innerHTML = `
        <div class="sentiment-bars">
            <div class="sentiment-bar-container">
                <div class="sentiment-label">
                    <span>😊 Positive</span>
                    <span>${data.positive} (${posPercent}%)</span>
                </div>
                <div class="sentiment-bar">
                    <div class="bar positive" style="width: ${posPercent}%"></div>
                </div>
            </div>
            <div class="sentiment-bar-container">
                <div class="sentiment-label">
                    <span>😐 Neutral</span>
                    <span>${data.neutral} (${neuPercent}%)</span>
                </div>
                <div class="sentiment-bar">
                    <div class="bar neutral" style="width: ${neuPercent}%"></div>
                </div>
            </div>
            <div class="sentiment-bar-container">
                <div class="sentiment-label">
                    <span>😟 Negative</span>
                    <span>${data.negative} (${negPercent}%)</span>
                </div>
                <div class="sentiment-bar">
                    <div class="bar negative" style="width: ${negPercent}%"></div>
                </div>
            </div>
            <div class="sentiment-bar-container">
                <div class="sentiment-label">
                    <span>⚠️ Toxic</span>
                    <span>${data.toxic} (${toxicPercent}%)</span>
                </div>
                <div class="sentiment-bar">
                    <div class="bar toxic" style="width: ${toxicPercent}%"></div>
                </div>
            </div>
        </div>
    `;
    } catch (error) {
        summaryDiv.innerHTML = `<div class="error">Error loading sentiment analysis</div>`;
    }
}