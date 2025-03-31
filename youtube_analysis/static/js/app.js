// Global state management
const state = {
    currentVideoId: null,
    currentSnapshotId: null,
    replyManagement: {
        currentCommentId: null,
        originalSuggestedReply: '',
        currentOffset: 0,
        hasMore: false
    }
};

// Initialize on page load
document.addEventListener('DOMContentLoaded', async function () {
    initializeEventListeners();
    handlePendingReply();
    await initializeFromUrlParams();
});

// Event listeners
function initializeEventListeners() {
    // Input field Enter key handling
    document.getElementById('video_id').addEventListener('keypress', function (e) {
        if (e.key === 'Enter') processVideo();
    });

    // Action buttons
    document.getElementById('processVideoBtn').addEventListener('click', processVideo);
    document.getElementById('loadMoreBtn').addEventListener('click', loadMoreComments);
}

// Initialize page from URL parameters
async function initializeFromUrlParams() {
    const urlParams = new URLSearchParams(window.location.search);
    const videoId = urlParams.get('video_id');
    const snapshotId = urlParams.get('snapshot_id');

    // Show posted comments section if needed
    const postedSection = document.getElementById('postedComments');
    if (postedSection.querySelector('.comments-list').children.length > 0) {
        postedSection.style.display = 'block';
    }

    setupPriorityFilter();

    if (videoId) {
        document.getElementById('video_id').value = videoId;
        state.currentVideoId = videoId;
        state.currentSnapshotId = snapshotId;

        // Initialize UI
        createYouTubeEmbed(videoId);
        enableAllSections();

        // Load data
        const [sentimentData, repliesData] = await Promise.all([
            updateSentimentSummary(),
            loadExistingReplies()
        ]);

        // Update counters and section visibility
        updateCommentCounters();
        
        // Update button text based on whether we have comments and replies
        if (snapshotId) {
            updateLoadCommentsButtonText(true); // If we have a snapshot, we have comments
        }
    }
}

// Helper to enable all sections
function enableAllSections() {
    document.querySelector('.sentiment-section').classList.remove('disabled');
    document.querySelector('.action-buttons').classList.remove('disabled');
    document.querySelector('.reply-management-section').classList.remove('disabled');
}

// Handle YouTube auth redirect with pending reply
function handlePendingReply() {
    const pendingReply = localStorage.getItem('pendingReply');
    if (!pendingReply) return;

    try {
        const replyData = JSON.parse(pendingReply);
        localStorage.removeItem('pendingReply');  // Clear immediately

        // Restore snapshot ID if saved
        if (replyData.snapshotId) {
            state.currentSnapshotId = replyData.snapshotId;
        }

        showToast('YouTube account connected! Posting your reply...', 'info');

        // Wait for page to fully load
        setTimeout(() => {
            const card = document.querySelector(replyData.cardSelector);
            if (card) {
                saveReply(replyData.commentId, replyData.replyText, 'posted', card);
            } else {
                showToast('Could not find the comment card. Please try again.', 'error');
            }
        }, 2000);
    } catch (e) {
        console.error('Error processing pending reply:', e);
    }
}

// Utility function for showing toast messages
function showToast(message, type = 'info') {
    const toastContainer = document.getElementById('toastContainer');
    if (!toastContainer) {
        const container = document.createElement('div');
        container.id = 'toastContainer';
        container.style.position = 'fixed';
        container.style.top = '20px';
        container.style.right = '20px';
        container.style.zIndex = '1050';
        document.body.appendChild(container);
    }

    const toastElement = document.createElement('div');
    toastElement.className = `toast align-items-center text-white bg-${type === 'error' ? 'danger' : type}`;
    toastElement.setAttribute('role', 'alert');
    toastElement.setAttribute('aria-live', 'assertive');
    toastElement.setAttribute('aria-atomic', 'true');

    toastElement.innerHTML = `
    <div class="d-flex">
        <div class="toast-body">${message}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
    </div>
    `;

    document.getElementById('toastContainer').appendChild(toastElement);
    const toast = new bootstrap.Toast(toastElement, { delay: 3000 });
    toast.show();
    return toast;
}