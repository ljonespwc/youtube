// Priority filtering logic
function setupPriorityFilter() {
    const prioritySlider = document.getElementById('prioritySlider');
    const priorityValue = document.getElementById('priorityValue');
    const priorityValueSmall = document.getElementById('priorityValueSmall');

    // Initial filter on page load
    filterCommentsByPriority(parseFloat(prioritySlider.value));

    // Update filter when slider changes
    prioritySlider.addEventListener('input', function () {
        const threshold = parseFloat(this.value);
        priorityValue.textContent = threshold;
        priorityValueSmall.textContent = threshold;
        filterCommentsByPriority(threshold);
    });
}

function filterCommentsByPriority(threshold) {
    // Only filter comments in the pending section
    const pendingSection = document.getElementById('pendingComments');
    const commentCards = pendingSection.querySelectorAll('.comment-card');

    let visibleCount = 0;
    let hiddenCount = 0;

    commentCards.forEach(card => {
        const priorityScore = parseFloat(card.getAttribute('data-priority-score') || '0');
        if (priorityScore >= threshold) {
            card.style.display = 'block';
            visibleCount++;
        } else {
            card.style.display = 'none';
            hiddenCount++;
        }
    });

    // Update UI to show how many comments are filtered
    const filterStatus = pendingSection.querySelector('.filter-status') ||
        document.createElement('div');
    filterStatus.className = 'filter-status text-muted small mt-2';

    if (hiddenCount > 0) {
        filterStatus.textContent = `${hiddenCount} comment${hiddenCount !== 1 ? 's' : ''} hidden by priority filter`;
        if (!pendingSection.querySelector('.filter-status')) {
            pendingSection.querySelector('h4').after(filterStatus);
        }
    } else {
        if (pendingSection.querySelector('.filter-status')) {
            pendingSection.querySelector('.filter-status').remove();
        }
    }
}

async function loadExistingReplies() {
    if (!state.currentVideoId) return;

    try {
        const response = await fetch(`/reply-management/get-replies/${state.currentVideoId}`);
        const data = await response.json();

        if (response.ok) {
            // Update pagination state
            state.replyManagement.currentOffset = data.processed_count || 0;
            state.replyManagement.hasMore = data.total_count > (data.processed_count || 0);

            // Display results and update button visibility
            if (data.results && data.results.length > 0) {
                displayResults(data.results);
                // Update button text if we have replies
                updateReplyButtonText(true);
            } else {
                // No replies yet
                updateReplyButtonText(false);
            }

            // Update button visibility based on hasMore state
            elements.loadMoreBtn.style.display = state.replyManagement.hasMore ? 'block' : 'none';
        }
    } catch (error) {
        console.error('Error loading replies:', error);
    }
}

async function analyzeCommentsForReplies() {
    try {
        const response = await fetch(`/reply-management/analyze/${state.currentVideoId}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                offset: 0  // Start with first batch
            })
        });

        const data = await response.json();

        if (response.ok) {
            // Update state
            state.replyManagement.currentOffset = data.next_offset;
            state.replyManagement.hasMore = data.has_more;

            // Display initial results
            displayResults(data.results);
        } else {
            throw new Error(data.error || 'Failed to analyze comments');
        }
    } catch (error) {
        showToast(error.message, 'error');
    }
}

function displayResults(comments, append = false) {
    if (!append) {
        // Clear all sections
        document.querySelectorAll('.comments-list').forEach(list => list.innerHTML = '');
    }

    if (!comments || comments.length === 0) {
        return;
    }

    // Group comments by status
    const commentsByStatus = {
        pending: [],
        saved: [],
        posted: [],
        archived: []
    };

    // When appending, we need to include existing comments in our grouping
    if (append) {
        // Collect existing comments first
        document.querySelectorAll('.comment-card').forEach(card => {
            const status = card.getAttribute('data-status');
            const commentId = card.getAttribute('data-comment-id');
            const priorityScore = parseFloat(card.getAttribute('data-priority-score') || '0');
            const suggestedReply = card.getAttribute('data-suggested-reply') || '';
            
            // Skip if this is a new comment we're about to add
            if (comments.some(c => c.comment_id === commentId)) {
                return;
            }
            
            // Create a simplified comment object for existing cards
            if (status && commentsByStatus[status]) {
                const existingComment = {
                    comment_id: commentId,
                    priority_score: priorityScore,
                    suggested_reply: suggestedReply,
                    status: status,
                    // We need these for recreating the card, get from DOM:
                    author: card.querySelector('.author-name')?.textContent || '',
                    text: card.querySelector('.comment-text')?.textContent || '',
                    reason: card.querySelector('.comment-reason')?.textContent.replace('Reason:', '').trim() || '',
                    like_count: parseInt(card.querySelector('.like-count')?.textContent.replace('👍', '') || '0')
                };
                commentsByStatus[status].push(existingComment);
            }
        });
    }

    // Add new comments to the appropriate groups
    comments.forEach(comment => {
        // Convert status to lowercase for consistent comparison
        const status = comment.status.toLowerCase();
        if (status in commentsByStatus) {
            commentsByStatus[status].push(comment);
        }
    });

    // Display comments in their respective sections, sorted by priority
    Object.entries(commentsByStatus).forEach(([status, statusComments]) => {
        const sectionId = `${status}Comments`;
        const section = document.getElementById(sectionId);

        if (!section) {
            console.warn(`Section with ID ${sectionId} not found`);
            return;
        }

        const commentsList = section.querySelector('.comments-list');

        if (!commentsList) {
            console.warn(`Comments list not found in section ${sectionId}`);
            return;
        }

        // Clear the section if we have comments to display
        if (statusComments.length > 0) {
            commentsList.innerHTML = '';
            
            // Sort comments by priority score (descending)
            statusComments.sort((a, b) => (b.priority_score || 0) - (a.priority_score || 0));
            
            // Add all comments to this section
            statusComments.forEach(comment => {
                const card = createCommentCard(comment);
                commentsList.appendChild(card);
            });
        }
    });

    // Always display posted section (no more toggling)
    const postedCommentsSection = document.getElementById('postedComments');
    postedCommentsSection.style.display = 'block';

    // After all the comments are added to their sections, apply the priority filter
    const priorityThreshold = parseFloat(document.getElementById('prioritySlider').value);
    filterCommentsByPriority(priorityThreshold);

    // Show/hide Load More button based on state
    const loadMoreBtn = document.getElementById('loadMoreBtn');
    loadMoreBtn.style.display = state.replyManagement.hasMore ? 'block' : 'none';

    // Update comment counters and section visibility
    updateCommentCounters();
}

// Update the reply section HTML to conditionally show buttons based on status
function createCommentCard(comment) {
    const card = document.createElement('div');
    card.className = 'comment-card';
    card.setAttribute('data-comment-id', comment.comment_id);
    card.setAttribute('data-priority-score', comment.priority_score || 0);
    card.setAttribute('data-suggested-reply', comment.suggested_reply || '');
    card.setAttribute('data-status', comment.status.toLowerCase());

    // Create the card content
    let likeDisplay = '';
    if (comment.like_count && comment.like_count > 0) {
        likeDisplay = `<span class="like-count">👍 ${comment.like_count}</span>`;
    }

    // Determine whether to show action buttons based on status
    const isPosted = comment.status.toLowerCase() === 'posted';
    const isArchived = comment.status.toLowerCase() === 'archived';
    const isReadOnly = isPosted || isArchived; // Combined check for read-only status
    
    // Simplify action buttons - read-only comments just get a close button
    const actionButtons = isReadOnly
        ? `<button class="btn btn-secondary close-btn">Close</button>`
        : `<button class="btn btn-secondary cancel-btn">Cancel</button>
           <button class="btn btn-primary save-btn">Save</button>
           <button class="btn btn-success post-btn">Save & Post</button>
           <button class="btn btn-outline-secondary archive-btn">Archive</button>`;

    // Create read-only textarea for posted and archived comments, editable for others
    const textareaAttributes = isReadOnly
        ? 'readonly class="reply-textarea posted-reply"'
        : 'class="reply-textarea"';

    card.innerHTML = `
    <div class="comment-header">
        <div class="comment-metadata">
            <span class="priority-score"><strong>Priority: ${(comment.priority_score || 0).toFixed(1)}</strong></span>
            <h6 class="author-name">${comment.author}</h6>
            ${likeDisplay}
        </div>
        <span class="comment-status status-${comment.status.toLowerCase()}">${comment.status}</span>
    </div>
    <div class="comment-body">
        <p class="comment-text">${comment.text}</p>
        ${comment.reason ? `<div class="comment-reason"><strong>Reason:</strong> ${comment.reason}</div>` : ''}
        <button class="toggle-reply-btn">View Reply</button>
    </div>
    <div class="reply-section">
        <textarea ${textareaAttributes} rows="6">${comment.suggested_reply || ''}</textarea>
        ${isReadOnly ? '' : '<div class="reply-editing-indicator">You\'ve made changes to this reply</div>'}
        <div class="reply-actions">
            ${actionButtons}
        </div>
    </div>
    `;

    // Add event listeners
    const toggleBtn = card.querySelector('.toggle-reply-btn');
    const replySection = card.querySelector('.reply-section');
    const textarea = card.querySelector('.reply-textarea');

    // Track original reply text
    let originalReply = comment.suggested_reply || '';

    // Toggle reply section
    toggleBtn.addEventListener('click', () => {
        replySection.classList.toggle('expanded');
        if (replySection.classList.contains('expanded')) {
            toggleBtn.textContent = 'Hide Reply';
            // Wait for animation to complete before focusing (only if editable)
            if (!isReadOnly) {
                setTimeout(() => {
                    textarea.focus();
                }, 300);
            }
        } else {
            toggleBtn.textContent = 'View Reply';
        }
    });

    // Only add these event listeners for editable comments
    if (!isReadOnly) {
        const editingIndicator = card.querySelector('.reply-editing-indicator');
        const cancelBtn = card.querySelector('.cancel-btn');
        const saveBtn = card.querySelector('.save-btn');
        const postBtn = card.querySelector('.post-btn');
        const archiveBtn = card.querySelector('.archive-btn');

        // Check for changes in reply text
        textarea.addEventListener('input', () => {
            if (textarea.value !== originalReply) {
                editingIndicator.style.display = 'block';
            } else {
                editingIndicator.style.display = 'none';
            }
        });

        // Cancel button - restore original text and close
        cancelBtn.addEventListener('click', () => {
            textarea.value = originalReply;
            editingIndicator.style.display = 'none';
            replySection.classList.remove('expanded');
            toggleBtn.textContent = 'View Reply';
        });

        // Save button
        saveBtn.addEventListener('click', () => {
            saveReply(comment.comment_id, textarea.value, 'saved', card);
        });

        // Post button
        postBtn.addEventListener('click', () => {
            saveReply(comment.comment_id, textarea.value, 'posted', card);
        });
        
        // Archive button
        archiveBtn.addEventListener('click', () => {
            archiveComment(comment.comment_id, card);
        });
    } else {
        // For read-only comments, just add close button functionality
        const closeBtn = card.querySelector('.close-btn');
        closeBtn.addEventListener('click', () => {
            replySection.classList.remove('expanded');
            toggleBtn.textContent = 'View Reply';
        });
    }

    return card;
}

function archiveComment(commentId, card) {
    // Show confirmation before archiving
    if (!confirm('Archive this comment? It will be moved to the archived section.')) {
        return;
    }

    const replyText = card.querySelector('.reply-textarea').value || '';
    const replySection = card.querySelector('.reply-section');
    const toggleBtn = card.querySelector('.toggle-reply-btn');

    // Show saving indicator
    const savingIndicator = document.createElement('div');
    savingIndicator.className = 'alert alert-info mt-2';
    savingIndicator.textContent = 'Archiving comment...';
    replySection.appendChild(savingIndicator);

    // Disable buttons while saving
    const buttons = card.querySelectorAll('button');
    buttons.forEach(btn => btn.disabled = true);

    fetch(`/reply-management/save-reply/${commentId}`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({
            reply: replyText,
            status: 'archived',
            priority_score: parseFloat(card.getAttribute('data-priority-score') || '0')
        })
    })
        .then(response => response.json())
        .then(data => {
            if (data.error) {
                throw new Error(data.error);
            }

            // Update the card
            card.setAttribute('data-status', 'archived');

            // Update status badge
            const statusBadge = card.querySelector('.comment-status');
            statusBadge.className = 'comment-status status-archived';
            statusBadge.textContent = 'Archived';

            // Show success message
            savingIndicator.className = 'alert alert-success mt-2';
            savingIndicator.textContent = 'Comment archived successfully!';

            // Move the card to archived section after a delay
            setTimeout(() => {
                moveComment(commentId, 'archived');

                // Close the reply section
                replySection.classList.remove('expanded');
                toggleBtn.textContent = 'View Reply';

                // Remove the indicator
                savingIndicator.remove();

                // Re-enable buttons
                buttons.forEach(btn => btn.disabled = false);

                // Update counters and section visibility
                updateCommentCounters();
            }, 1500);
        })
        .catch(error => {
            // Show error message
            savingIndicator.className = 'alert alert-danger mt-2';
            savingIndicator.textContent = error.message || 'Error archiving comment';

            // Re-enable buttons after a delay
            setTimeout(() => {
                buttons.forEach(btn => btn.disabled = false);
            }, 3000);
        });
}

// Add function to move comment between sections
function moveComment(commentId, newStatus) {
    const card = document.querySelector(`[data-comment-id="${commentId}"]`);
    if (!card) return;

    const sourceSection = card.closest('.comment-section');
    const targetSection = document.getElementById(`${newStatus.toLowerCase()}Comments`);

    // Animate the move
    card.style.transition = 'all 0.5s ease';
    card.style.opacity = '0';

    setTimeout(() => {
        // If moving to posted or archived, transform the reply interface
        if (newStatus.toLowerCase() === 'posted') {
            // Update the card interface for posted status
            transformToPostedInterface(card);
        } else if (newStatus.toLowerCase() === 'archived') {
            // Update the card interface for archived status
            transformToArchivedInterface(card);
        }

        // Move the card to target section
        targetSection.querySelector('.comments-list').appendChild(card);
        
        // Make sure target section is visible
        targetSection.style.display = 'block';
        
        card.style.opacity = '1';
        
        // Update counters and section visibility after moving
        updateCommentCounters();
    }, 500);
}

// Add this new helper function
function transformToPostedInterface(card) {
    // Get the reply section and textarea
    const replySection = card.querySelector('.reply-section');
    const textarea = card.querySelector('.reply-textarea');
    const replyActions = card.querySelector('.reply-actions');

    // Make textarea readonly
    textarea.setAttribute('readonly', true);
    textarea.classList.add('posted-reply');

    // Replace the reply actions with just a close button
    replyActions.innerHTML = `<button class="btn btn-secondary close-btn">Close</button>`;

    // Add event listener to the new close button
    const closeBtn = replyActions.querySelector('.close-btn');
    closeBtn.addEventListener('click', () => {
        replySection.classList.remove('expanded');
        card.querySelector('.toggle-reply-btn').textContent = 'View Reply';
    });

    // Remove any editing indicators
    const editingIndicator = card.querySelector('.reply-editing-indicator');
    if (editingIndicator) {
        editingIndicator.remove();
    }
}

function transformToArchivedInterface(card) {
    // Get the reply section and textarea
    const replySection = card.querySelector('.reply-section');
    const textarea = card.querySelector('.reply-textarea');
    const replyActions = card.querySelector('.reply-actions');

    // Make textarea readonly
    textarea.setAttribute('readonly', true);
    textarea.classList.add('archived-reply');

    // Replace the reply actions with just a close button
    replyActions.innerHTML = `<button class="btn btn-secondary close-btn">Close</button>`;

    // Add event listener to the new close button
    const closeBtn = replyActions.querySelector('.close-btn');
    closeBtn.addEventListener('click', () => {
        replySection.classList.remove('expanded');
        card.querySelector('.toggle-reply-btn').textContent = 'View Reply';
    });

    // Remove any editing indicators
    const editingIndicator = card.querySelector('.reply-editing-indicator');
    if (editingIndicator) {
        editingIndicator.remove();
    }
}

function updateReplyButtonText(hasExistingReplies) {
    const loadMoreBtn = document.getElementById('loadMoreBtn');
    if (loadMoreBtn) {
        const buttonText = loadMoreBtn.querySelector('.button-text');
        if (buttonText) {
            buttonText.textContent = hasExistingReplies ? 'Generate More Replies' : 'Generate Replies';
        }
    }
}

async function loadMoreComments() {
    const loadMoreBtn = document.getElementById('loadMoreBtn');
    const spinner = loadMoreBtn.querySelector('.spinner-border');
    const buttonText = loadMoreBtn.querySelector('.button-text');
    const processingDetails = loadMoreBtn.querySelector('.processing-details');
    
    // Track retries
    let retryCount = 0;
    const maxRetries = 3; // Maximum number of retry attempts
    
    async function attemptLoad() {
        try {
            // Initial button state
            loadMoreBtn.disabled = true;
            spinner.classList.remove('d-none');
            
            if (retryCount > 0) {
                buttonText.textContent = `Retrying...`;
                processingDetails.textContent = `(Attempt ${retryCount}/${maxRetries})`;
            } else {
                buttonText.textContent = 'Processing comments...';
                processingDetails.textContent = '';
            }

            const response = await fetch(`/reply-management/analyze/${state.currentVideoId}`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    offset: state.replyManagement.currentOffset
                })
            });

            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.error || 'Failed to load more comments');
            }

            // Update state
            state.replyManagement.currentOffset = data.next_offset;
            state.replyManagement.hasMore = data.has_more;

            // Display new results in append mode
            displayResults(data.results, true);

            // After displaying results, explicitly call the filter
            const priorityThreshold = parseFloat(document.getElementById('prioritySlider').value);
            filterCommentsByPriority(priorityThreshold);

            // Reset button after a short delay with appropriate text
            setTimeout(() => {
                loadMoreBtn.disabled = false;
                spinner.classList.add('d-none');
                
                if (data.has_more) {
                    buttonText.textContent = 'Generate More Replies';
                    processingDetails.textContent = `(Batch ${data.current_batch || 1} of ${data.total_batches || '?'} complete)`;
                    loadMoreBtn.classList.remove('completed');
                } else {
                    buttonText.textContent = 'All Comments Processed ✓';
                    loadMoreBtn.classList.add('completed');
                    processingDetails.textContent = '';
                    
                    // Disable the button after a delay but make sure it remains visible
                    setTimeout(() => {
                        loadMoreBtn.disabled = true;
                        // Ensure the button remains visible
                        loadMoreBtn.style.display = 'block';
                    }, 3000);
                }
            }, 1000);
            
            // Success! Show a success message if we were retrying
            if (retryCount > 0) {
                showToast('Successfully processed the batch after retrying', 'success');
            }

        } catch (error) {
            console.error('Error loading more comments:', error);
            
            // Handle retry logic
            if (retryCount < maxRetries) {
                retryCount++;
                
                // Show retry message
                showToast(`Error processing batch. Retrying in a moment...`, 'warning');
                
                // Exponential backoff - wait longer between each retry
                const backoffTime = 2000 * Math.pow(2, retryCount - 1); // 2s, 4s, 8s
                
                // Update button text to show waiting status
                buttonText.textContent = `Waiting to retry...`;
                processingDetails.textContent = `(${backoffTime/1000}s before attempt ${retryCount}/${maxRetries})`;
                
                // Wait and try again
                await new Promise(resolve => setTimeout(resolve, backoffTime));
                return attemptLoad(); // Recursive retry
            } else {
                // We've exhausted retries
                showToast(`Failed after ${maxRetries} attempts. Please try again later.`, 'error');
                loadMoreBtn.disabled = false;
                spinner.classList.add('d-none');
                buttonText.textContent = 'Try Again';
                processingDetails.textContent = '(Previous attempt failed)';
                loadMoreBtn.classList.remove('completed');
                // Ensure the button remains visible
                loadMoreBtn.style.display = 'block';
            }
        }
    }
    
    // Start the load attempt
    await attemptLoad();
}

function getBadgeClass(status) {
    switch (status) {
        case 'saved':
            return 'bg-primary';
        case 'posted':
            return 'bg-success';
        case 'rejected':
            return 'bg-danger';
        default:
            return 'bg-warning';
    }
}

function saveReply(commentId, replyText, status, card) {
    if (!replyText.trim()) {
        showToast('Reply text cannot be empty', 'error');
        return;
    }

    const priorityScore = card.getAttribute('data-priority-score');
    const replySection = card.querySelector('.reply-section');
    const toggleBtn = card.querySelector('.toggle-reply-btn');

    // Show saving indicator
    const savingIndicator = document.createElement('div');
    savingIndicator.className = 'alert alert-info mt-2';
    savingIndicator.textContent = status === 'posted' ?
        'Posting reply to YouTube...' : 'Saving reply...';
    replySection.appendChild(savingIndicator);

    // Disable buttons while saving
    const buttons = card.querySelectorAll('button');
    buttons.forEach(btn => btn.disabled = true);

    // Determine which endpoint to use
    const endpoint = status === 'posted'
        ? `/reply-management/post-to-youtube/${commentId}`
        : `/reply-management/save-reply/${commentId}`;

    fetch(endpoint, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({
            reply: replyText,
            status: status,
            priority_score: parseFloat(priorityScore)
        })
    })
        .then(response => response.json())
        .then(data => {
            if (data.error) {
                throw new Error(data.error);
            }

            // Check if we need YouTube authorization
            if (data.needs_auth) {
                // Store the current state in localStorage
                localStorage.setItem('pendingReply', JSON.stringify({
                    commentId: commentId,
                    replyText: replyText,
                    cardSelector: `[data-comment-id="${commentId}"]`,
                    snapshotId: state.currentSnapshotId
                }));

                // Redirect to YouTube auth
                window.location.href = data.auth_url;
                return;
            }

            // Update the card
            card.setAttribute('data-suggested-reply', replyText);
            card.setAttribute('data-status', status.toLowerCase());

            // Update status badge
            const statusBadge = card.querySelector('.comment-status');
            statusBadge.className = `comment-status status-${status.toLowerCase()}`;
            statusBadge.textContent = status;

            // Show success message
            savingIndicator.className = 'alert alert-success mt-2';
            savingIndicator.textContent = status === 'posted' ?
                'Reply posted to YouTube!' :
                'Reply saved successfully!';

            // Move the card to appropriate section after a delay
            setTimeout(() => {
                moveComment(commentId, status);

                // Close the reply section
                replySection.classList.remove('expanded');
                toggleBtn.textContent = 'View Reply';

                // Remove the indicator
                savingIndicator.remove();

                // Re-enable buttons
                buttons.forEach(btn => btn.disabled = false);

                // Update counters and section visibility
                updateCommentCounters();

                // Show confetti for posted replies
                if (status === 'posted') {
                    confetti({
                        particleCount: 100,
                        spread: 70,
                        origin: { y: 0.6 }
                    });

                    // Refresh sentiment analysis to ensure it works after posting
                    updateSentimentSummary();
                }
            }, 1500);
        })
        .catch(error => {
            // Show error message
            savingIndicator.className = 'alert alert-danger mt-2';
            savingIndicator.textContent = error.message || 'Error saving reply';

            // Re-enable buttons after a delay
            setTimeout(() => {
                buttons.forEach(btn => btn.disabled = false);
            }, 3000);
        });
}

function updateCommentStatus(commentId, status) {
    // Find the comment row and update its status
    const commentRow = document.querySelector(`[data-comment-id="${commentId}"]`);
    if (commentRow) {
        const statusBadge = commentRow.querySelector('.reply-status');
        if (statusBadge) {
            statusBadge.textContent = status;
            statusBadge.classList.remove('bg-warning', 'bg-success', 'bg-info');

            switch (status) {
                case 'ACCEPTED':
                    statusBadge.classList.add('bg-success');
                    break;
                case 'EDITED':
                    statusBadge.classList.add('bg-info');
                    break;
                default:
                    statusBadge.classList.add('bg-warning');
            }
        }
    }
}

// Update comment counter badges
function updateCommentCounters() {
    const sections = ['pending', 'saved', 'posted', 'archived'];
    
    sections.forEach(status => {
        const count = document.querySelectorAll(`#${status}Comments .comment-card`).length;
        const badge = document.querySelector(`.${status}-count`);
        if (badge) {
            badge.textContent = count;
            
            // Handle section visibility (except for pending)
            if (status !== 'pending') {
                const section = document.getElementById(`${status}Comments`);
                if (section) {
                    // Show section if it has comments, hide if empty
                    section.style.display = count > 0 ? 'block' : 'none';
                }
            }
        }
    });
}

function cleanupReplyManagement() {
    state.replyManagement.currentCommentId = null;
    state.replyManagement.originalSuggestedReply = '';
    document.getElementById('replyText').value = '';
    const saveStatus = document.getElementById('saveStatus');
    saveStatus.classList.add('d-none');
    saveStatus.textContent = '';
}