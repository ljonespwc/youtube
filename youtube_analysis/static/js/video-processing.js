// Video processing DOM element references
const elements = {
    progressContainer: document.getElementById('progress_container'),
    progressFill: document.getElementById('progress_fill'),
    processingStatus: document.getElementById('processing_status'),
    loadMoreBtn: document.getElementById('loadMoreBtn'),
    videoInput: document.getElementById('video_id'),
    container: document.querySelector('.container'),
    inputGroup: document.querySelector('.input-group-custom')
};

// Utility functions
function showAlert(message, type = 'info') {
    const alertDiv = document.createElement('div');
    alertDiv.className = `alert alert-${type} alert-dismissible fade show`;
    alertDiv.innerHTML = `
    ${message}
    <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
    `;

    // More reliable way to insert the alert
    const container = document.querySelector('.container');
    if (container) {
        // Instead of relying on inputGroup, insert at the beginning of container
        const firstChild = container.firstChild;
        if (firstChild) {
            container.insertBefore(alertDiv, firstChild);
        } else {
            container.appendChild(alertDiv);
        }
    } else {
        // Fallback - append to body if container not found
        document.body.appendChild(alertDiv);
    }
}

function enableSections() {
    const sections = ['sentiment-section', 'action-buttons', 'reply-management-section', 'reply-context-section'];
    sections.forEach(section => {
        document.querySelector(`.${section}`).classList.remove('disabled');
    });
}

function updateProgress(processed, total, message = null) {
    const percentage = Math.min(100, Math.round((processed / total) * 100));
    elements.progressFill.style.width = `${percentage}%`;
    elements.progressFill.querySelector('.progress-text').textContent = `${percentage}%`;
    if (message) {
        elements.processingStatus.textContent = message;
    }
}

function hideProgressBar(delay = 2000) {
    setTimeout(() => {
        elements.progressContainer.style.display = 'none';
    }, delay);
}

function extractVideoId(input) {
    // Handle different YouTube URL formats, including IDs with hyphens
    const patterns = [
        /(?:youtube\.com\/watch\?v=|youtu\.be\/)([a-zA-Z0-9_-]{11})/, // Standard and shortened URLs
        /youtube\.com\/embed\/([a-zA-Z0-9_-]{11})/, // Embed URLs
        /^([a-zA-Z0-9_-]{11})$/ // Direct video ID
    ];

    for (let pattern of patterns) {
        const match = input.match(pattern);
        if (match) {
            return match[1];  // Return the captured video ID
        }
    }
    return null;  // Return null if no valid ID found
}

function isValidYouTubeID(input) {
    const videoId = extractVideoId(input);
    return videoId !== null;
}

function createYouTubeEmbed(videoId) {
    const playerDiv = document.getElementById('youtube_player');
    playerDiv.innerHTML = `
    <iframe 
            src="https://www.youtube.com/embed/${videoId}" 
            frameborder="0" 
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" 
            allowfullscreen>
    </iframe>
    `;
}

const showLoading = (elementId) => {
    const element = document.getElementById(elementId);
    element.innerHTML = '<div class="loading">Processing...</div>';
};

const showError = (elementId, message) => {
    const element = document.getElementById(elementId);
    element.innerHTML = `<div class="error">${message}</div>`;
};

const debounce = (func, wait) => {
    let timeout;
    return function executedFunction(...args) {
        const later = () => {
            clearTimeout(timeout);
            func(...args);
        };
        clearTimeout(timeout);
        timeout = setTimeout(later, wait);
    };
};

// Status handlers
const statusHandlers = {
    comments_added: async (data) => {
        updateProgress(data.total_processed, data.total_to_process);
        elements.processingStatus.textContent = `Processed ${data.total_new_comments} new comments`;

        showAlert(data.message);
        enableSections();

        elements.loadMoreBtn.style.display = 'block';
        await updateSentimentSummary();
        hideProgressBar();
    },

    already_processed: async (data) => {
        elements.progressContainer.style.display = 'none';
        if (data.message) {
            showAlert(data.message);
        }

        state.currentSnapshotId = data.snapshot_id;
        enableSections();

        await Promise.all([
            updateSentimentSummary(),
            loadExistingReplies()
        ]);
        hideProgressBar(0);
    },

    initiated: async (data) => {
        if (data.will_be_capped) {
            showAlert(
                `This video has ${data.total_comments.toLocaleString()} total comments (including replies). ` +
                `Analysis will be capped at ${data.max_comments.toLocaleString()} top-level comments.`,
                'warning'
            );
        }

        state.currentSnapshotId = data.snapshot_id;
        state.replyManagement.currentOffset = 0;
        state.replyManagement.hasMore = true;
        elements.loadMoreBtn.style.display = 'block';

        return true; // Continue with batch processing
    }
};

// Main process video function
async function processVideo() {
    const videoId = extractVideoId(elements.videoInput.value.trim());

    if (!videoId) {
        showError('youtube_player', 'Please enter a valid YouTube Video URL or ID');
        return;
    }

    elements.videoInput.value = videoId;

    try {
        elements.progressContainer.style.display = 'block';
        state.currentVideoId = videoId;
        createYouTubeEmbed(videoId);

        // Initial processing
        const initResponse = await fetch('/process_video', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded',
            },
            body: `video_id=${encodeURIComponent(videoId)}${state.currentSnapshotId ? '&snapshot_id=' + encodeURIComponent(state.currentSnapshotId) : ''}`
        });

        const initData = await initResponse.json();
        if (!initResponse.ok) {
            showAlert(initData.error, 'danger');
            elements.progressContainer.style.display = 'none';
            return;
        }

        // Update button text based on whether we have existing comments
        updateLoadCommentsButtonText(initData.status === 'already_processed' || initData.status === 'comments_added');

        // Handle initial status
        const handler = statusHandlers[initData.status];
        if (handler) {
            const continueBatch = await handler(initData);
            if (!continueBatch) return;
        }

        // Batch processing for new videos
        if (initData.status === 'initiated') {
            let processing = true;
            while (processing) {
                const batchResponse = await fetch(`/process_batch/${videoId}`, {
                    method: 'POST'
                });
                const batchData = await batchResponse.json();

                if (!batchResponse.ok) {
                    throw new Error(batchData.error || 'Failed to process batch');
                }

                updateProgress(
                    batchData.processed,
                    batchData.total,
                    `Processing transcript and comments... ${batchData.processed}/${batchData.total}`
                );

                if (batchData.status === 'completed') {
                    processing = false;

                    if (batchData.message) {
                        showAlert(batchData.message);
                    }

                    enableSections();

                    // Reset reply management state
                    state.replyManagement.currentOffset = 0;
                    state.replyManagement.hasMore = true;
                    elements.loadMoreBtn.style.display = 'block';

                    await updateSentimentSummary();
                    hideProgressBar();
                }

                await new Promise(resolve => setTimeout(resolve, 1000));
            }
        }

    } catch (error) {
        showError('youtube_player', `Error: ${error.message}`);
        elements.progressContainer.style.display = 'none';
    }
}

async function createNewSnapshot() {
    try {
        const response = await fetch('/create_new_snapshot', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded',
            },
            body: `video_id=${encodeURIComponent(state.currentVideoId)}`
        });

        if (!response.ok) {
            throw new Error('Failed to create new snapshot');
        }

        // Redirect with video ID parameter
        const data = await response.json();
        window.location.href = `/?video_id=${state.currentVideoId}&snapshot_id=${data.snapshot_id}`;
    } catch (error) {
        console.error('Error creating new snapshot:', error);
    }
}

function updateLoadCommentsButtonText(hasExistingComments) {
    const processVideoBtn = document.getElementById('processVideoBtn');
    if (processVideoBtn) {
        processVideoBtn.textContent = hasExistingComments ? 'LOAD MORE COMMENTS' : 'LOAD COMMENTS';
    }
}