/* Gemini AI Assistant 2.0 — Chat, Multimodal Documents/Vision, & Real-Time Gemini Live Voice */

(function () {
  'use strict';

  const DEFAULT_SYSTEM_INSTRUCTION =
    'You are a highly intelligent, friendly, accurate, and helpful AI assistant. ' +
    'Answer questions clearly and correctly. Explain difficult topics in simple language when appropriate. ' +
    'Provide complete programming examples when requested. Use structured formatting, headings, ' +
    'bullet points, and code blocks where useful. Do not invent facts. If you are uncertain, explain ' +
    'the uncertainty. Maintain relevant conversation context.';

  const SUGGESTED_PROMPTS = [
    {
      tag: 'Code Generation',
      text: 'Write a clean Python Flask REST API example with SQLite CRUD and error handling.',
    },
    {
      tag: 'Document Analysis',
      text: 'Upload a PDF, DOCX, XLSX, PPTX, or code file with the paperclip button and ask me to summarize or explain it.',
    },
    {
      tag: 'Vision & Screenshots',
      text: 'Paste a screenshot (Ctrl+V) or drop an image to debug code errors, solve math, or explain diagrams.',
    },
    {
      tag: 'Real-Time Voice',
      text: 'Click "Start Voice Chat" above for natural two-way Gemini Live audio with instant interruption.',
    },
  ];

  const currentHost = window.location.hostname || '127.0.0.1';
  const API_BASE =
    window.API_BASE ||
    (window.location.port === '5500' || window.location.port === '8010'
      ? ''
      : `http://${currentHost}:8010`);

  const WS_BASE = `ws://${currentHost}:8010`;

  const state = {
    conversations: [],
    activeConversationId: null,
    messages: [],
    models: { textModels: [], liveModels: [], defaultModel: 'gemini-3.5-flash-lite' },
    settings: {
      model: 'gemini-3.5-flash-lite',
      liveModel: 'gemini-2.5-flash-native-audio-preview-12-2025',
      systemInstruction: DEFAULT_SYSTEM_INSTRUCTION,
      voiceEnabled: true,
      autoPlayResponses: false,
      voiceName: '',
      speechRate: 1.0,
      speechPitch: 1.0,
      speechVolume: 1.0,
      voiceLanguage: 'en-US',
      theme: 'dark',
      sidebarCollapsed: false,
    },
    apiStatus: { configured: false, maskedKey: 'Not configured' },
    attachments: [], // processed documents, images & audio for the active conversation only
    draftAttachmentsByConv: {},
    stoppedDocConvs: {},
    liveWeb: false,
    isUploading: false,
    isStreaming: false,
    abortController: null,
    lastFailedRequest: null, // { text, attachments, skipUserSave }
    feedbackMap: {},
    speakingMessageId: null,
    stt: {
      supported: Boolean(window.SpeechRecognition || window.webkitSpeechRecognition),
      active: false,
      recognition: null,
      baseText: '',
    },
    voiceModal: {
      open: false,
      muted: false,
      level: 'idle', // 'level1' | 'level2'
      orbState: 'idle', // 'idle' | 'listening' | 'thinking' | 'speaking'
      recognition: null,
      shouldListen: false,
      audioCtx: null,
      mediaStream: null,
      analyserRaf: null,
      workletNode: null,
      liveWs: null,
      liveProcessor: null,
      livePlaybackTime: 0,
      activeSources: [],
      liveVoices: ['Puck', 'Charon', 'Kore', 'Fenrir', 'Aoede'],
      selectedLiveVoice: 'Puck',
      bargeInFrames: 0,
      userCaptionBuf: '',
      assistantCaptionBuf: '',
    },
  };

  /* -------------------- DOM References -------------------- */
  const el = {
    mainArea: document.getElementById('main-area'),
    dropOverlay: document.getElementById('drop-overlay'),
    sidebar: document.getElementById('sidebar'),
    sidebarBackdrop: document.getElementById('sidebar-backdrop'),
    btnCollapseSidebar: document.getElementById('btn-collapse-sidebar'),
    btnExpandSidebar: document.getElementById('btn-expand-sidebar'),
    btnNewChat: document.getElementById('btn-new-chat'),
    searchInput: document.getElementById('search-conversations'),
    convList: document.getElementById('conversation-list'),
    apiStatusPill: document.getElementById('api-status-pill'),
    apiStatusText: document.getElementById('api-status-text'),
    btnOpenSettings: document.getElementById('btn-open-settings'),
    btnTopbarSettings: document.getElementById('btn-topbar-settings'),
    btnToggleTheme: document.getElementById('btn-toggle-theme'),
    activeChatTitle: document.getElementById('active-chat-title'),
    quickModelSelect: document.getElementById('quick-model-select'),
    chatViewport: document.getElementById('chat-viewport'),
    welcomeScreen: document.getElementById('welcome-screen'),
    suggestedCards: document.getElementById('suggested-cards'),
    messagesContainer: document.getElementById('messages-container'),
    composerBanner: document.getElementById('composer-status-banner'),
    uploadProgressWrap: document.getElementById('upload-progress-wrap'),
    uploadProgressLabel: document.getElementById('upload-progress-label'),
    uploadProgressPct: document.getElementById('upload-progress-pct'),
    uploadProgressBar: document.getElementById('upload-progress-bar'),
    attachmentsPreviewList: document.getElementById('attachments-preview-list'),
    activeDocBar: document.getElementById('active-doc-bar'),
    activeDocLabel: document.getElementById('active-doc-label'),
    btnStopDoc: document.getElementById('btn-stop-doc'),
    docQuickActions: document.getElementById('doc-quick-actions'),
    fileDocInput: document.getElementById('file-doc-input'),
    fileImgInput: document.getElementById('file-img-input'),
    fileAudioInput: document.getElementById('file-audio-input'),
    fileAnyInput: document.getElementById('file-any-input'),
    btnAttach: document.getElementById('btn-attach'),
    attachMenu: document.getElementById('attach-menu'),
    menuUploadDoc: document.getElementById('menu-upload-doc'),
    menuUploadMulti: document.getElementById('menu-upload-multi'),
    menuBrowseFiles: document.getElementById('menu-browse-files'),
    menuUploadAudio: document.getElementById('menu-upload-audio'),
    btnAttachImage: document.getElementById('btn-attach-image'),
    btnLiveWeb: document.getElementById('btn-live-web'),
    messageInput: document.getElementById('message-input'),
    btnClearInput: document.getElementById('btn-clear-input'),
    btnMicStt: document.getElementById('btn-mic-stt'),
    btnVoiceModeMini: document.getElementById('btn-voice-mode-mini'),
    btnStartVoiceChat: document.getElementById('btn-start-voice-chat'),
    btnSend: document.getElementById('btn-send'),
    btnStopGen: document.getElementById('btn-stop-gen'),
    sttLiveIndicator: document.getElementById('stt-live-indicator'),

    // Lightbox
    imageLightbox: document.getElementById('image-lightbox'),
    btnCloseLightbox: document.getElementById('btn-close-lightbox'),
    lightboxImg: document.getElementById('lightbox-img'),
    lightboxCaption: document.getElementById('lightbox-caption'),

    // Voice Modal
    voiceModal: document.getElementById('voice-modal'),
    voiceEngineBadge: document.getElementById('voice-engine-badge'),
    btnEndVoice: document.getElementById('btn-end-voice'),
    voiceOrb: document.getElementById('voice-orb'),
    voiceStateLabel: document.getElementById('voice-state-label'),
    voiceWaveform: document.getElementById('voice-waveform'),
    voiceLiveCaption: document.getElementById('voice-live-caption'),
    voiceTranscript: document.getElementById('voice-transcript'),
    btnVoiceMute: document.getElementById('btn-voice-mute'),
    btnVoiceInterrupt: document.getElementById('btn-voice-interrupt'),
    voiceModalSelect: document.getElementById('voice-modal-select'),
    voiceSpeedSlider: document.getElementById('voice-speed-slider'),
    voiceSpeedVal: document.getElementById('voice-speed-val'),
    voiceVolSlider: document.getElementById('voice-vol-slider'),
    voiceVolVal: document.getElementById('voice-vol-val'),

    // Settings Modal
    settingsModal: document.getElementById('settings-modal'),
    btnCloseSettings: document.getElementById('btn-close-settings'),
    btnCancelSettings: document.getElementById('btn-cancel-settings'),
    btnSaveSettings: document.getElementById('btn-save-settings'),
    setModel: document.getElementById('set-model'),
    setLiveModel: document.getElementById('set-live-model'),
    setSystemInstruction: document.getElementById('set-system-instruction'),
    btnTestApi: document.getElementById('btn-test-api'),
    btnResetSystem: document.getElementById('btn-reset-system'),
    testApiResult: document.getElementById('test-api-result'),
    setVoiceEnabled: document.getElementById('set-voice-enabled'),
    setAutoplay: document.getElementById('set-autoplay'),
    setVoiceLang: document.getElementById('set-voice-lang'),
    setVoiceName: document.getElementById('set-voice-name'),
    setSpeechRate: document.getElementById('set-speech-rate'),
    setSpeedLabel: document.getElementById('set-speed-label'),
    setTheme: document.getElementById('set-theme'),
    setSidebarCollapsed: document.getElementById('set-sidebar-collapsed'),
  };

  /* -------------------- Utilities -------------------- */

  function escHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  }

  async function apiRequest(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json';
    }
    const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `Request failed (HTTP ${res.status})`);
      err.status = res.status;
      err.code = data.code || 'api_error';
      err.data = data;
      throw err;
    }
    return data;
  }

  function showComposerBanner(message, retryable = false) {
    el.composerBanner.innerHTML = '';
    const span = document.createElement('span');
    span.textContent = message;
    el.composerBanner.appendChild(span);

    const actions = document.createElement('div');
    actions.style.display = 'flex';
    actions.style.gap = '8px';

    if (retryable && state.lastFailedRequest) {
      const retryBtn = document.createElement('button');
      retryBtn.type = 'button';
      retryBtn.className = 'msg-action-btn active';
      retryBtn.textContent = 'Retry';
      retryBtn.onclick = () => {
        const req = state.lastFailedRequest;
        hideComposerBanner();
        if (req) {
          sendChatMessage(req.text, {
            skipUserSave: req.skipUserSave,
            attachmentsOverride: req.attachments,
          });
        }
      };
      actions.appendChild(retryBtn);
    }

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'msg-action-btn';
    closeBtn.textContent = 'Dismiss';
    closeBtn.onclick = hideComposerBanner;
    actions.appendChild(closeBtn);

    el.composerBanner.appendChild(actions);
    el.composerBanner.classList.remove('hidden');
  }

  function hideComposerBanner() {
    el.composerBanner.classList.add('hidden');
    el.composerBanner.innerHTML = '';
  }

  function autoResizeInput() {
    el.messageInput.style.height = 'auto';
    el.messageInput.style.height = `${Math.min(el.messageInput.scrollHeight, 180)}px`;
    const hasText = el.messageInput.value.trim().length > 0;
    el.btnClearInput.classList.toggle('hidden', !hasText);
    el.btnSend.disabled =
      state.isStreaming || state.isUploading || (!hasText && state.attachments.length === 0);
  }

  function scrollChatToBottom() {
    el.chatViewport.scrollTop = el.chatViewport.scrollHeight;
  }

  function renderSafeMarkdown(container, markdownText) {
    const text = String(markdownText || '');
    if (window.marked && window.DOMPurify) {
      window.marked.setOptions({ breaks: true, gfm: true });
      const rawHtml = window.marked.parse(text);
      const cleanHtml = window.DOMPurify.sanitize(rawHtml);
      container.innerHTML = cleanHtml;
    } else {
      container.innerHTML = `<p style="white-space:pre-wrap">${escHtml(text)}</p>`;
    }

    container.querySelectorAll('a[href]').forEach((anchor) => {
      anchor.setAttribute('target', '_blank');
      anchor.setAttribute('rel', 'noopener noreferrer');
    });

    const preBlocks = container.querySelectorAll('pre');
    preBlocks.forEach((pre) => {
      const code = pre.querySelector('code');
      const cls = code ? code.className || '' : '';
      const langMatch = cls.match(/language-([a-z0-9_+-]+)/i);
      const langLabel = langMatch ? langMatch[1] : 'code';

      const wrapper = document.createElement('div');
      wrapper.className = 'code-block-wrap';

      const header = document.createElement('div');
      header.className = 'code-block-header';
      header.innerHTML = `<span>${escHtml(langLabel)}</span>`;

      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'btn-copy-code';
      copyBtn.textContent = 'Copy Code';
      copyBtn.onclick = async () => {
        try {
          await navigator.clipboard.writeText(code ? code.textContent : pre.textContent);
          copyBtn.textContent = 'Copied!';
          setTimeout(() => (copyBtn.textContent = 'Copy Code'), 1600);
        } catch {
          copyBtn.textContent = 'Failed';
        }
      };
      header.appendChild(copyBtn);

      pre.parentNode.insertBefore(wrapper, pre);
      wrapper.appendChild(header);
      wrapper.appendChild(pre);

      if (window.Prism && code) {
        try {
          window.Prism.highlightElement(code);
        } catch {
          // Ignore highlighting fallback
        }
      }
    });
  }

  /* -------------------- File & Image Upload Manager -------------------- */

  const DOC_QUICK_ACTIONS = [
    { label: '✨ Summarize', prompt: 'Summarize the attached document(s) concisely with key points.' },
    { label: '📌 Key Topics', prompt: 'Extract the main topics and important findings from the attached document(s).' },
    { label: '📖 Explain Simply', prompt: 'Explain the contents of the attached document(s) in simple, clear terms.' },
    { label: '🐞 Find Issues', prompt: 'Review the attached file(s) and point out any bugs, errors, or gaps.' },
  ];

  function renderDocQuickActions() {
    if (!el.docQuickActions) return;
    const hasDocs = state.attachments.some((att) => att.kind === 'document');
    el.docQuickActions.innerHTML = '';
    if (!hasDocs) {
      el.docQuickActions.classList.add('hidden');
      return;
    }
    el.docQuickActions.classList.remove('hidden');
    DOC_QUICK_ACTIONS.forEach((act) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'doc-action-pill';
      btn.textContent = act.label;
      btn.onclick = () => sendChatMessage(act.prompt, { useStagedAttachments: true });
      el.docQuickActions.appendChild(btn);
    });
  }

  function renderAttachmentPreviews() {
    el.attachmentsPreviewList.innerHTML = '';
    if (state.attachments.length === 0) {
      el.attachmentsPreviewList.classList.add('hidden');
      renderDocQuickActions();
      autoResizeInput();
      return;
    }

    el.attachmentsPreviewList.classList.remove('hidden');
    state.attachments.forEach((att, idx) => {
      const chip = document.createElement('div');
      chip.className = 'att-chip';

      if (att.kind === 'image' && att.thumbnailDataUrl) {
        const img = document.createElement('img');
        img.src = att.thumbnailDataUrl;
        img.alt = att.name;
        img.className = 'att-chip-thumb';
        chip.appendChild(img);
      } else {
        const badge = document.createElement('div');
        badge.className = 'att-chip-icon';
        badge.textContent = att.kind === 'audio' ? '🎵' : (att.extension || '.file').replace('.', '').slice(0, 4);
        chip.appendChild(badge);
      }

      const meta = document.createElement('div');
      meta.className = 'att-chip-meta';
      const detail =
        att.kind === 'image'
          ? `${att.width}×${att.height} · ${formatBytes(att.processedSizeBytes || att.sizeBytes)}`
          : `${(att.extension || '').toUpperCase().replace('.', '')} · ${formatBytes(att.sizeBytes)}`;
      meta.innerHTML = `
        <div class="att-chip-name" title="${escHtml(att.name)}">${escHtml(att.name)}</div>
        <div class="att-chip-sub">${escHtml(detail)}</div>
      `;
      chip.appendChild(meta);

      const removeBtn = document.createElement('button');
      removeBtn.type = 'button';
      removeBtn.className = 'att-chip-remove';
      removeBtn.title = 'Remove attachment';
      removeBtn.innerHTML = '&times;';
      removeBtn.onclick = () => {
        state.attachments.splice(idx, 1);
        state.draftAttachmentsByConv[getDraftKey()] = state.attachments;
        renderAttachmentPreviews();
      };
      chip.appendChild(removeBtn);

      el.attachmentsPreviewList.appendChild(chip);
    });
    renderDocQuickActions();
    autoResizeInput();
  }

  function getDraftKey(convId = state.activeConversationId) {
    return convId || '__new__';
  }

  function switchDraftAttachments(nextConvId) {
    const prevKey = getDraftKey(state.activeConversationId);
    state.draftAttachmentsByConv[prevKey] = [...state.attachments];
    const nextKey = getDraftKey(nextConvId);
    state.attachments = [...(state.draftAttachmentsByConv[nextKey] || [])];
  }

  function uploadFilesToBackend(fileList) {
    const files = Array.from(fileList || []).filter(Boolean);
    if (files.length === 0) return;

    const uploadConvId = state.activeConversationId || null;
    const targetDraftKey = getDraftKey(uploadConvId);

    hideComposerBanner();
    state.isUploading = true;
    autoResizeInput();
    el.uploadProgressWrap.classList.remove('hidden');
    el.uploadProgressBar.style.width = '0%';
    el.uploadProgressPct.textContent = '0%';
    el.uploadProgressLabel.textContent =
      files.length === 1
        ? `Processing ${files[0].name}...`
        : `Processing ${files.length} files...`;

    const formData = new FormData();
    if (uploadConvId) {
      formData.append('conversationId', uploadConvId);
    }
    files.forEach((f) => formData.append('files', f, f.name || 'pasted-image.png'));

    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_BASE}/api/upload`, true);

    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable) {
        const pct = Math.min(95, Math.round((evt.loaded / evt.total) * 95));
        el.uploadProgressBar.style.width = `${pct}%`;
        el.uploadProgressPct.textContent = `${pct}%`;
      }
    };

    xhr.onload = () => {
      state.isUploading = false;
      el.uploadProgressBar.style.width = '100%';
      el.uploadProgressPct.textContent = '100%';
      setTimeout(() => el.uploadProgressWrap.classList.add('hidden'), 260);

      let data = {};
      try {
        data = JSON.parse(xhr.responseText || '{}');
      } catch {
        data = {};
      }

      if (xhr.status >= 200 && xhr.status < 300 && Array.isArray(data.attachments)) {
        state.stoppedDocConvs[targetDraftKey] = false;
        const stamped = data.attachments.map((att) =>
          uploadConvId ? { ...att, conversationId: uploadConvId } : att
        );
        const existing = state.draftAttachmentsByConv[targetDraftKey] || [];
        state.draftAttachmentsByConv[targetDraftKey] = [...existing, ...stamped];
        if (getDraftKey(state.activeConversationId) === targetDraftKey) {
          state.attachments = [...state.draftAttachmentsByConv[targetDraftKey]];
          renderAttachmentPreviews();
          renderActiveDocBar();
        }
      } else {
        showComposerBanner(data.error || `Upload failed (HTTP ${xhr.status}).`);
        autoResizeInput();
      }
    };

    xhr.onerror = () => {
      state.isUploading = false;
      el.uploadProgressWrap.classList.add('hidden');
      showComposerBanner('File upload failed. Check that the Python backend is running.');
      autoResizeInput();
    };

    xhr.send(formData);
  }

  function openLightbox(src, caption) {
    el.lightboxImg.src = src;
    el.lightboxCaption.textContent = caption || '';
    el.imageLightbox.classList.remove('hidden');
  }

  /* -------------------- Theme & Sidebar -------------------- */

  function applyTheme(theme) {
    const val = theme === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', val);
  }

  function applySidebarState() {
    const collapsed = Boolean(state.settings.sidebarCollapsed);
    el.sidebar.classList.toggle('collapsed', collapsed);
    const isMobile = window.innerWidth <= 820;
    el.sidebarBackdrop.classList.toggle('hidden', collapsed || !isMobile);
  }

  function updateApiStatusPill() {
    el.apiStatusPill.classList.remove('status-checking', 'status-ok', 'status-warn', 'status-error');
    if (state.apiStatus.configured) {
      el.apiStatusPill.classList.add('status-ok');
      el.apiStatusText.textContent = `Gemini Ready · ${state.settings.model}`;
    } else {
      el.apiStatusPill.classList.add('status-warn');
      el.apiStatusText.textContent = 'API Key Missing (.env)';
    }
  }

  /* -------------------- Sidebar Conversations -------------------- */

  function renderConversations() {
    el.convList.innerHTML = '';
    if (state.conversations.length === 0) {
      const empty = document.createElement('div');
      empty.style.padding = '14px 10px';
      empty.style.fontSize = '12px';
      empty.style.color = 'var(--text-muted)';
      empty.textContent = 'No conversations yet.';
      el.convList.appendChild(empty);
      return;
    }

    state.conversations.forEach((conv) => {
      const item = document.createElement('div');
      item.className = `conv-item${conv.id === state.activeConversationId ? ' active' : ''}`;
      item.onclick = () => loadConversation(conv.id);

      const titleSpan = document.createElement('span');
      titleSpan.className = 'conv-title';
      titleSpan.textContent = conv.title || 'New Chat';
      item.appendChild(titleSpan);

      const actions = document.createElement('div');
      actions.className = 'conv-actions';

      const openTabLink = document.createElement('a');
      openTabLink.className = 'conv-mini-btn';
      openTabLink.href = `?chat=${encodeURIComponent(conv.id)}`;
      openTabLink.target = '_blank';
      openTabLink.rel = 'noopener noreferrer';
      openTabLink.title = 'Open conversation in new tab';
      openTabLink.textContent = '↗';
      openTabLink.onclick = (e) => {
        e.stopPropagation();
      };

      const renameBtn = document.createElement('button');
      renameBtn.type = 'button';
      renameBtn.className = 'conv-mini-btn';
      renameBtn.title = 'Rename';
      renameBtn.textContent = '✎';
      renameBtn.onclick = async (e) => {
        e.stopPropagation();
        const nextTitle = window.prompt('Rename conversation:', conv.title);
        if (!nextTitle || !nextTitle.trim()) return;
        const res = await apiRequest(`/api/conversations/${encodeURIComponent(conv.id)}`, {
          method: 'PATCH',
          body: JSON.stringify({ title: nextTitle.trim() }),
        });
        conv.title = res.conversation.title;
        if (state.activeConversationId === conv.id) {
          el.activeChatTitle.textContent = conv.title;
        }
        renderConversations();
      };

      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'conv-mini-btn del';
      delBtn.title = 'Delete';
      delBtn.textContent = '✕';
      delBtn.onclick = async (e) => {
        e.stopPropagation();
        await apiRequest(`/api/conversations/${encodeURIComponent(conv.id)}`, { method: 'DELETE' });
        state.conversations = state.conversations.filter((c) => c.id !== conv.id);
        if (state.activeConversationId === conv.id) {
          startNewChatView();
        } else {
          renderConversations();
        }
      };

      actions.appendChild(openTabLink);
      actions.appendChild(renameBtn);
      actions.appendChild(delBtn);
      item.appendChild(actions);
      el.convList.appendChild(item);
    });
  }

  async function refreshConversations(search = '') {
    const q = search ? `?q=${encodeURIComponent(search)}` : '';
    const data = await apiRequest(`/api/conversations${q}`);
    state.conversations = data.conversations || [];
    renderConversations();
  }

  function syncUrlConversation(convId) {
    try {
      const url = new URL(window.location.href);
      if (convId) url.searchParams.set('chat', convId);
      else url.searchParams.delete('chat');
      window.history.replaceState({}, '', url.toString());
    } catch {
      // Ignore history sync errors
    }
  }

  async function loadConversation(convId) {
    stopSpeechSynthesis();
    const data = await apiRequest(`/api/conversations/${encodeURIComponent(convId)}`);
    const conv = data.conversation;
    switchDraftAttachments(conv.id);
    state.activeConversationId = conv.id;
    state.messages = conv.messages || [];
    el.activeChatTitle.textContent = conv.title || 'New Chat';
    syncUrlConversation(conv.id);
    renderAttachmentPreviews();
    renderConversations();
    renderMessages();
    if (window.innerWidth <= 820) {
      state.settings.sidebarCollapsed = true;
      applySidebarState();
    }
  }

  function startNewChatView() {
    stopSpeechSynthesis();
    switchDraftAttachments(null);
    state.activeConversationId = null;
    state.messages = [];
    el.activeChatTitle.textContent = 'New Chat';
    syncUrlConversation(null);
    renderAttachmentPreviews();
    renderConversations();
    renderMessages();
    el.messageInput.focus();
  }

  /* -------------------- Welcome & Messages Rendering -------------------- */

  function renderSuggestions() {
    el.suggestedCards.innerHTML = '';
    SUGGESTED_PROMPTS.forEach((item) => {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'suggestion-card';
      card.innerHTML = `
        <div class="suggestion-tag">${escHtml(item.tag)}</div>
        <div class="suggestion-text">${escHtml(item.text)}</div>
      `;
      card.onclick = () => {
        if (item.tag === 'Document Analysis') {
          el.fileDocInput.click();
        } else if (item.tag === 'Vision & Screenshots') {
          el.fileImgInput.click();
        } else if (item.tag === 'Real-Time Voice') {
          openVoiceConversationModal();
        } else {
          sendChatMessage(item.text);
        }
      };
      el.suggestedCards.appendChild(card);
    });
  }

  function buildMusicPlayerCard(att, shouldAutoPlay = false) {
    const card = document.createElement('div');
    card.className = 'music-player-card';

    const head = document.createElement('div');
    head.className = 'music-player-head';

    if (att.artworkUrl) {
      const art = document.createElement('img');
      art.src = att.artworkUrl;
      art.alt = att.title || 'Album art';
      art.className = 'music-player-art';
      head.appendChild(art);
    } else {
      const artFallback = document.createElement('div');
      artFallback.className = 'music-player-art';
      artFallback.textContent = '🎵';
      head.appendChild(artFallback);
    }

    const meta = document.createElement('div');
    meta.className = 'music-player-meta';
    meta.innerHTML = `
      <div class="music-player-title">${escHtml(att.title || att.name || 'Audio Track')}</div>
      <div class="music-player-artist">${escHtml(att.artist || 'Audio Player')}</div>
    `;
    head.appendChild(meta);

    if (att.youtubeUrl) {
      const ytLink = document.createElement('a');
      ytLink.href = att.youtubeUrl;
      ytLink.target = '_blank';
      ytLink.rel = 'noopener noreferrer';
      ytLink.className = 'music-player-yt-btn';
      ytLink.textContent = '▶ YouTube';
      head.appendChild(ytLink);
    }

    card.appendChild(head);

    if (att.previewUrl) {
      const audio = document.createElement('audio');
      audio.className = 'music-player-audio';
      audio.controls = true;
      audio.preload = 'metadata';
      audio.src = att.previewUrl;
      if (shouldAutoPlay) {
        audio.autoplay = true;
        audio.play().catch(() => {});
      }
      card.appendChild(audio);
    }

    return card;
  }

  function renderMessageAttachments(container, attachments, shouldAutoPlay = false) {
    if (!Array.isArray(attachments) || attachments.length === 0) return;
    const gallery = document.createElement('div');
    gallery.className = 'msg-attachments';

    attachments.forEach((att) => {
      if (att.kind === 'image' && att.thumbnailDataUrl) {
        const imgBtn = document.createElement('button');
        imgBtn.type = 'button';
        imgBtn.className = 'msg-att-img-btn';
        imgBtn.title = `View ${att.name}`;
        const img = document.createElement('img');
        img.src = att.thumbnailDataUrl;
        img.alt = att.name || 'Image attachment';
        imgBtn.appendChild(img);
        imgBtn.onclick = () => openLightbox(att.thumbnailDataUrl, att.name);
        gallery.appendChild(imgBtn);
      } else if (att.kind === 'song' || att.kind === 'audio') {
        gallery.appendChild(buildMusicPlayerCard(att, shouldAutoPlay));
      } else {
        const docPill = document.createElement('div');
        docPill.className = 'msg-att-doc';
        docPill.innerHTML = `<span>📄</span><span>${escHtml(att.name)}</span><span style="opacity:.7">(${formatBytes(att.sizeBytes)})</span>`;
        gallery.appendChild(docPill);
      }
    });

    container.appendChild(gallery);
  }

  function renderActiveDocBar() {
    if (!el.activeDocBar || !el.activeDocLabel) return;
    const convKey = getDraftKey();
    if (state.stoppedDocConvs[convKey]) {
      el.activeDocBar.classList.add('hidden');
      return;
    }
    const docNames = [];
    state.messages.forEach((msg) => {
      if (Array.isArray(msg.attachments)) {
        msg.attachments.forEach((att) => {
          if (att.kind === 'document' && att.name && !docNames.includes(att.name)) {
            docNames.push(att.name);
          }
        });
      }
    });
    if (docNames.length === 0) {
      el.activeDocBar.classList.add('hidden');
      return;
    }
    el.activeDocBar.classList.remove('hidden');
    el.activeDocLabel.textContent = `📄 Active document(s): ${docNames.join(', ')}`;
  }

  function renderMessages() {
    const hasMessages = state.messages.length > 0;
    el.welcomeScreen.classList.toggle('hidden', hasMessages);
    el.messagesContainer.classList.toggle('hidden', !hasMessages);
    el.messagesContainer.innerHTML = '';
    renderActiveDocBar();

    state.messages.forEach((msg, idx) => {
      const row = document.createElement('div');
      row.className = `msg-row ${msg.role}`;

      if (msg.role === 'assistant') {
        const avatar = document.createElement('img');
        avatar.src = './assets/icons/novapulse-icon.svg';
        avatar.alt = 'NovaPulse AI';
        avatar.className = 'msg-avatar';
        row.appendChild(avatar);
      }

      const wrap = document.createElement('div');
      wrap.className = 'msg-bubble-wrap';

      if (msg.role === 'user' && Array.isArray(msg.attachments) && msg.attachments.length > 0) {
        renderMessageAttachments(wrap, msg.attachments, msg.autoPlayAudio);
      }

      const bubble = document.createElement('div');
      bubble.className = `msg-bubble${msg.isError ? ' is-error' : ''}`;

      if (msg.role === 'user') {
        bubble.textContent = msg.content;
      } else {
        bubble.classList.add('markdown-body');
        if (msg.isLoading && !msg.content) {
          bubble.innerHTML = '<div class="typing-dots"><span></span><span></span><span></span></div>';
        } else {
          renderSafeMarkdown(bubble, msg.content);
        }
      }

      wrap.appendChild(bubble);

      if (msg.role === 'assistant' && Array.isArray(msg.attachments) && msg.attachments.length > 0) {
        renderMessageAttachments(wrap, msg.attachments, msg.autoPlayAudio);
      }

      if (msg.role === 'assistant' && !msg.isLoading) {
        const actions = document.createElement('div');
        actions.className = 'msg-actions';

        const copyBtn = document.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className = 'msg-action-btn';
        copyBtn.textContent = 'Copy';
        copyBtn.onclick = async () => {
          await navigator.clipboard.writeText(msg.content || '').catch(() => {});
          copyBtn.textContent = 'Copied';
          setTimeout(() => (copyBtn.textContent = 'Copy'), 1500);
        };
        actions.appendChild(copyBtn);

        if (state.settings.voiceEnabled && 'speechSynthesis' in window && !msg.isError) {
          const isSpeakingThis = state.speakingMessageId === msg.id;
          const speakBtn = document.createElement('button');
          speakBtn.type = 'button';
          speakBtn.className = `msg-action-btn${isSpeakingThis ? ' active' : ''}`;
          speakBtn.textContent = isSpeakingThis ? 'Stop Voice' : 'Read Aloud';
          speakBtn.onclick = () => {
            if (state.speakingMessageId === msg.id) stopSpeechSynthesis();
            else speakOutLoud(msg.content, msg.id);
          };
          actions.appendChild(speakBtn);
        }

        const prevUser = [...state.messages].slice(0, idx).reverse().find((m) => m.role === 'user');
        if (prevUser && idx === state.messages.length - 1) {
          const regenBtn = document.createElement('button');
          regenBtn.type = 'button';
          regenBtn.className = 'msg-action-btn';
          regenBtn.textContent = msg.isError ? 'Retry Request' : 'Regenerate';
          regenBtn.onclick = () =>
            sendChatMessage(prevUser.content, { skipUserSave: !msg.isError });
          actions.appendChild(regenBtn);
        }

        if (!msg.isError) {
          const upBtn = document.createElement('button');
          upBtn.type = 'button';
          upBtn.className = `msg-action-btn${state.feedbackMap[msg.id] === 'up' ? ' active' : ''}`;
          upBtn.textContent = '👍';
          upBtn.onclick = () => {
            state.feedbackMap[msg.id] = state.feedbackMap[msg.id] === 'up' ? null : 'up';
            renderMessages();
          };

          const downBtn = document.createElement('button');
          downBtn.type = 'button';
          downBtn.className = `msg-action-btn${state.feedbackMap[msg.id] === 'down' ? ' active' : ''}`;
          downBtn.textContent = '👎';
          downBtn.onclick = () => {
            state.feedbackMap[msg.id] = state.feedbackMap[msg.id] === 'down' ? null : 'down';
            renderMessages();
          };
          actions.appendChild(upBtn);
          actions.appendChild(downBtn);
        }

        wrap.appendChild(actions);
      }

      row.appendChild(wrap);
      el.messagesContainer.appendChild(row);
    });

    scrollChatToBottom();
  }

  /* -------------------- Chat Streaming & Sending -------------------- */

  function setStreamingUi(active) {
    state.isStreaming = active;
    el.btnSend.classList.toggle('hidden', active);
    el.btnStopGen.classList.toggle('hidden', !active);
    autoResizeInput();
  }

  async function sendChatMessage(rawText, opts = {}) {
    if (state.isStreaming || state.isUploading) return;
    hideComposerBanner();
    stopSpeechSynthesis();

    const messageText = (rawText !== undefined ? rawText : el.messageInput.value).trim();
    const useStaged = rawText === undefined || Boolean(opts.useStagedAttachments);
    const outgoingAttachments = opts.attachmentsOverride
      ? opts.attachmentsOverride
      : useStaged
      ? [...state.attachments]
      : [];

    if (!messageText && outgoingAttachments.length === 0) return;

    const displayUserText =
      messageText ||
      (outgoingAttachments.some((a) => a.kind === 'image')
        ? 'Please analyze the attached image(s).'
        : outgoingAttachments.some((a) => a.kind === 'audio')
        ? 'Playing the uploaded audio track.'
        : 'Please summarize and explain the attached document(s).');

    if (useStaged) {
      if (rawText === undefined) el.messageInput.value = '';
      state.attachments = [];
      state.draftAttachmentsByConv[getDraftKey()] = [];
      renderAttachmentPreviews();
      autoResizeInput();
    }

    const skipUserSave = Boolean(opts.skipUserSave);
    if (!skipUserSave) {
      state.messages.push({
        id: `local-u-${Date.now()}`,
        role: 'user',
        content: displayUserText,
        attachments: outgoingAttachments,
      });
    } else if (state.messages.length && state.messages[state.messages.length - 1].role === 'assistant') {
      state.messages.pop();
    }

    const assistantDraft = {
      id: `local-a-${Date.now()}`,
      role: 'assistant',
      content: '',
      isLoading: true,
    };
    state.messages.push(assistantDraft);
    renderMessages();

    const controller = new AbortController();
    state.abortController = controller;
    setStreamingUi(true);
    state.lastFailedRequest = {
      text: messageText,
      attachments: outgoingAttachments,
      skipUserSave,
    };

    try {
      const response = await fetch(`${API_BASE}/api/chat/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify({
          conversationId: state.activeConversationId,
          message: messageText,
          attachments: outgoingAttachments,
          model: state.settings.model,
          voiceMode: false,
          liveWeb: state.liveWeb,
          useDocumentContext: !state.stoppedDocConvs[getDraftKey()],
          skipUserSave,
        }),
      });

      const contentType = response.headers.get('Content-Type') || '';
      if (!response.ok || !contentType.includes('text/event-stream')) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.error || `Request failed (HTTP ${response.status})`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const events = buffer.split('\n\n');
        buffer = events.pop() || '';

        for (const rawEvent of events) {
          const lines = rawEvent.split('\n');
          let eventName = 'message';
          let dataStr = '';
          for (const line of lines) {
            if (line.startsWith('event:')) eventName = line.slice(6).trim();
            else if (line.startsWith('data:')) dataStr += line.slice(5).trim();
          }
          if (!dataStr) continue;
          const payload = JSON.parse(dataStr);

          if (eventName === 'meta') {
            if (payload.conversationId) {
              state.activeConversationId = payload.conversationId;
              syncUrlConversation(payload.conversationId);
            }
            if (Array.isArray(payload.media) && payload.media.length > 0) {
              assistantDraft.attachments = payload.media;
              assistantDraft.autoPlayAudio = true;
            }
          } else if (eventName === 'chunk') {
            assistantDraft.isLoading = false;
            assistantDraft.content += payload.text || '';
            const lastBubble = el.messagesContainer.querySelector('.msg-row.assistant:last-child .msg-bubble');
            if (lastBubble) {
              renderSafeMarkdown(lastBubble, assistantDraft.content);
              scrollChatToBottom();
            } else {
              renderMessages();
            }
          } else if (eventName === 'done') {
            assistantDraft.isLoading = false;
            if (payload.assistantMessage) assistantDraft.id = payload.assistantMessage.id;
            if (payload.conversation) {
              state.activeConversationId = payload.conversation.id;
              syncUrlConversation(payload.conversation.id);
              el.activeChatTitle.textContent = payload.conversation.title || 'New Chat';
              const serverMsgs = payload.conversation.messages || state.messages;
              if (assistantDraft.autoPlayAudio && serverMsgs.length > 0) {
                serverMsgs[serverMsgs.length - 1].autoPlayAudio = true;
              }
              state.messages = serverMsgs;
            }
            state.lastFailedRequest = null;
            await refreshConversations(el.searchInput.value.trim());
            renderMessages();
            if (state.settings.voiceEnabled && state.settings.autoPlayResponses) {
              speakOutLoud(assistantDraft.content, assistantDraft.id);
            }
          } else if (eventName === 'error') {
            throw new Error(payload.error || 'Gemini failed to generate a response.');
          }
        }
      }
    } catch (err) {
      assistantDraft.isLoading = false;
      if (err.name === 'AbortError') {
        if (!assistantDraft.content) assistantDraft.content = '*(Generation stopped by user)*';
        renderMessages();
      } else {
        assistantDraft.isError = true;
        assistantDraft.content = `**Error:** ${err.message}`;
        renderMessages();
        showComposerBanner(err.message, true);
      }
    } finally {
      state.abortController = null;
      setStreamingUi(false);
    }
  }

  /* -------------------- Text-to-Speech (Browser SpeechSynthesis) -------------------- */

  function populateVoiceLists() {
    if (!('speechSynthesis' in window)) return;
    const voices = window.speechSynthesis.getVoices();
    const current = state.settings.voiceName || '';
    el.setVoiceName.innerHTML = '<option value="">Default System Voice</option>';
    voices.forEach((v) => {
      const opt = document.createElement('option');
      opt.value = v.name;
      opt.textContent = `${v.name} (${v.lang})`;
      if (v.name === current) opt.selected = true;
      el.setVoiceName.appendChild(opt);
    });
  }

  function populateVoiceModalVoices(isLiveMode) {
    el.voiceModalSelect.innerHTML = '';
    if (isLiveMode) {
      state.voiceModal.liveVoices.forEach((name) => {
        const opt = document.createElement('option');
        opt.value = name;
        opt.textContent = `Gemini Voice: ${name}`;
        if (name === state.voiceModal.selectedLiveVoice) opt.selected = true;
        el.voiceModalSelect.appendChild(opt);
      });
    } else if ('speechSynthesis' in window) {
      el.voiceModalSelect.innerHTML = '<option value="">Default System Voice</option>';
      window.speechSynthesis.getVoices().forEach((v) => {
        const opt = document.createElement('option');
        opt.value = v.name;
        opt.textContent = `${v.name} (${v.lang})`;
        if (v.name === state.settings.voiceName) opt.selected = true;
        el.voiceModalSelect.appendChild(opt);
      });
    }
  }

  function cleanTextForSpeech(markdownText) {
    return String(markdownText || '')
      .replace(/```[\s\S]*?```/g, ' Code snippet omitted. ')
      .replace(/`([^`]+)`/g, '$1')
      .replace(/[#>*_~\-]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function stopSpeechSynthesis() {
    if ('speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    if (state.speakingMessageId) {
      state.speakingMessageId = null;
      renderMessages();
    }
  }

  function speakOutLoud(text, messageId = null, onEnd = null) {
    if (!('speechSynthesis' in window) || !state.settings.voiceEnabled) {
      if (onEnd) onEnd();
      return;
    }
    stopSpeechSynthesis();
    const spoken = cleanTextForSpeech(text);
    if (!spoken) {
      if (onEnd) onEnd();
      return;
    }

    const utt = new SpeechSynthesisUtterance(spoken);
    utt.lang = state.settings.voiceLanguage || 'en-US';
    utt.rate = Number(state.settings.speechRate || 1.0);
    utt.pitch = Number(state.settings.speechPitch || 1.0);
    utt.volume = Number(state.settings.speechVolume ?? 1.0);

    const voices = window.speechSynthesis.getVoices();
    if (state.settings.voiceName) {
      const found = voices.find((v) => v.name === state.settings.voiceName);
      if (found) utt.voice = found;
    }

    state.speakingMessageId = messageId;
    if (messageId) renderMessages();

    utt.onend = () => {
      state.speakingMessageId = null;
      if (messageId) renderMessages();
      if (onEnd) onEnd();
    };
    utt.onerror = () => {
      state.speakingMessageId = null;
      if (messageId) renderMessages();
      if (onEnd) onEnd();
    };
    window.speechSynthesis.speak(utt);
  }

  /* -------------------- MODE A: Speech-to-Text Mic Input -------------------- */

  function stopSttInput() {
    state.stt.active = false;
    el.btnMicStt.classList.remove('recording');
    el.sttLiveIndicator.classList.add('hidden');
    el.sttLiveIndicator.textContent = '';
    if (state.stt.recognition) {
      try {
        state.stt.recognition.onend = null;
        state.stt.recognition.stop();
      } catch {
        // Ignore
      }
      state.stt.recognition = null;
    }
  }

  function toggleSttInput() {
    if (!state.stt.supported) {
      showComposerBanner('SpeechRecognition is not supported in this browser. Use Chrome or Edge, or type manually.');
      return;
    }
    if (state.stt.active) {
      stopSttInput();
      return;
    }

    hideComposerBanner();
    const Ctor = window.SpeechRecognition || window.webkitSpeechRecognition;
    const rec = new Ctor();
    rec.continuous = true;
    rec.interimResults = true;
    rec.lang = state.settings.voiceLanguage || 'en-US';

    state.stt.baseText = el.messageInput.value.trim();
    state.stt.active = true;
    state.stt.recognition = rec;
    el.btnMicStt.classList.add('recording');
    el.sttLiveIndicator.classList.remove('hidden');
    el.sttLiveIndicator.textContent = `Listening (${rec.lang})...`;

    rec.onresult = (event) => {
      let finalSegment = '';
      let interimSegment = '';
      for (let i = 0; i < event.results.length; i++) {
        const piece = event.results[i][0]?.transcript || '';
        if (event.results[i].isFinal) finalSegment += piece + ' ';
        else interimSegment += piece;
      }
      const combined = [state.stt.baseText, finalSegment.trim(), interimSegment.trim()]
        .filter(Boolean)
        .join(' ');
      el.messageInput.value = combined;
      autoResizeInput();
      el.sttLiveIndicator.textContent = interimSegment
        ? `Heard: "${interimSegment.trim()}"`
        : `Listening (${rec.lang})...`;
    };

    rec.onerror = (err) => {
      if (err.error === 'not-allowed' || err.error === 'service-not-allowed') {
        showComposerBanner('Microphone permission was denied. Allow mic access in browser settings or type manually.');
      } else if (err.error !== 'aborted' && err.error !== 'no-speech') {
        showComposerBanner(`Voice input error: ${err.error}. You can continue typing.`);
      }
      stopSttInput();
    };

    rec.onend = () => {
      if (state.stt.active) stopSttInput();
    };

    try {
      rec.start();
    } catch {
      showComposerBanner('Could not start microphone recognition.');
      stopSttInput();
    }
  }

  /* -------------------- MODE B: Real-Time Two-Way Gemini Live Voice (AudioWorklet + WebSocket) -------------------- */

  function initWaveformBars() {
    el.voiceWaveform.innerHTML = '';
    for (let i = 0; i < 28; i++) {
      const bar = document.createElement('div');
      bar.className = 'wave-bar';
      el.voiceWaveform.appendChild(bar);
    }
  }

  function setVoiceOrbState(orbState, label, caption) {
    state.voiceModal.orbState = orbState;
    el.voiceOrb.className = `voice-orb state-${orbState}`;
    el.voiceStateLabel.textContent = label;
    if (caption !== undefined) el.voiceLiveCaption.textContent = caption;
  }

  function appendVoiceTranscript(role, text) {
    if (!text || !text.trim()) return;
    const line = document.createElement('div');
    line.className = `vt-line ${role}`;
    line.innerHTML = `<strong>${role === 'user' ? 'You' : 'Gemini'}:</strong> ${escHtml(text)}`;
    el.voiceTranscript.appendChild(line);
    el.voiceTranscript.scrollTop = el.voiceTranscript.scrollHeight;
  }

  async function initVoiceAudioGraph() {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
    state.voiceModal.mediaStream = stream;

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    const ctx = new AudioCtx();
    if (ctx.state === 'suspended') {
      await ctx.resume();
    }
    state.voiceModal.audioCtx = ctx;
    state.voiceModal.livePlaybackTime = ctx.currentTime;

    const src = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 64;
    analyser.smoothingTimeConstant = 0.78;
    src.connect(analyser);

    const data = new Uint8Array(analyser.frequencyBinCount);
    const bars = el.voiceWaveform.children;

    const tick = () => {
      if (!state.voiceModal.open) return;
      analyser.getByteFrequencyData(data);
      for (let i = 0; i < bars.length; i++) {
        let lvl = 0.14;
        if (state.voiceModal.orbState === 'speaking') {
          lvl = 0.25 + 0.6 * Math.abs(Math.sin(Date.now() / 130 + i * 0.6));
        } else if (!state.voiceModal.muted && state.voiceModal.orbState === 'listening') {
          lvl = Math.max(0.14, (data[i % data.length] / 255) * 1.35);
        }
        bars[i].style.height = `${Math.min(100, Math.round(lvl * 100))}%`;
      }
      state.voiceModal.analyserRaf = requestAnimationFrame(tick);
    };
    state.voiceModal.analyserRaf = requestAnimationFrame(tick);

    return { stream, ctx, src };
  }

  function stopLiveAudioPlayback() {
    state.voiceModal.activeSources.forEach((src) => {
      try {
        src.onended = null;
        src.stop();
      } catch {
        /* ignore */
      }
    });
    state.voiceModal.activeSources = [];
    if (state.voiceModal.audioCtx) {
      state.voiceModal.livePlaybackTime = state.voiceModal.audioCtx.currentTime;
    }
  }

  function schedulePcm24kChunk(arrayBuffer) {
    const ctx = state.voiceModal.audioCtx;
    if (!ctx || !state.voiceModal.open) return;

    const int16 = new Int16Array(arrayBuffer);
    if (int16.length === 0) return;
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) {
      float32[i] = int16[i] / 32768;
    }

    const buf = ctx.createBuffer(1, float32.length, 24000);
    buf.getChannelData(0).set(float32);

    const src = ctx.createBufferSource();
    src.buffer = buf;

    const gain = ctx.createGain();
    gain.gain.value = Number(state.settings.speechVolume ?? 1.0);
    src.connect(gain);
    gain.connect(ctx.destination);

    const now = ctx.currentTime;
    const startAt = Math.max(now + 0.015, state.voiceModal.livePlaybackTime || now);
    src.start(startAt);
    state.voiceModal.livePlaybackTime = startAt + buf.duration;
    state.voiceModal.activeSources.push(src);

    setVoiceOrbState(
      'speaking',
      'Gemini Live Speaking',
      state.voiceModal.assistantCaptionBuf || 'Speak anytime to interrupt...'
    );

    src.onended = () => {
      state.voiceModal.activeSources = state.voiceModal.activeSources.filter((s) => s !== src);
      if (
        state.voiceModal.activeSources.length === 0 &&
        state.voiceModal.open &&
        state.voiceModal.level === 'level2'
      ) {
        setVoiceOrbState(
          state.voiceModal.muted ? 'idle' : 'listening',
          state.voiceModal.muted ? 'Microphone Muted' : 'Listening (Gemini Live)',
          state.voiceModal.muted ? 'Click Unmute Mic to continue' : 'Speak naturally — listening continuously...'
        );
      }
    };
  }

  function handleMicFrameForLive(pcmBuffer, rms) {
    const ws = state.voiceModal.liveWs;
    if (!state.voiceModal.open || state.voiceModal.muted || !ws || ws.readyState !== WebSocket.OPEN) {
      return;
    }

    // Immediate client-side barge-in detection while Gemini is speaking
    if (state.voiceModal.activeSources.length > 0 && rms > 0.055) {
      state.voiceModal.bargeInFrames += 1;
      if (state.voiceModal.bargeInFrames >= 3) {
        state.voiceModal.bargeInFrames = 0;
        stopLiveAudioPlayback();
        setVoiceOrbState('listening', 'Interrupted — Listening', 'Go ahead, I am listening...');
      }
    } else {
      state.voiceModal.bargeInFrames = 0;
    }

    ws.send(pcmBuffer);
  }

  async function attachAudioCaptureNode(audioSetup) {
    const { ctx, src } = audioSetup;
    if (ctx.audioWorklet) {
      try {
        await ctx.audioWorklet.addModule('./audio-processor.js');
        const worklet = new AudioWorkletNode(ctx, 'pcm16-capture-processor');
        worklet.port.onmessage = (evt) => {
          const { pcm, rms } = evt.data || {};
          if (pcm) handleMicFrameForLive(pcm, rms || 0);
        };
        // Route through zero-gain sink so AudioWorklet stays active without echoing mic
        const silentGain = ctx.createGain();
        silentGain.gain.value = 0;
        src.connect(worklet);
        worklet.connect(silentGain);
        silentGain.connect(ctx.destination);
        state.voiceModal.workletNode = worklet;
        return;
      } catch {
        // Fall through to ScriptProcessor fallback if AudioWorklet module fails
      }
    }

    const processor = ctx.createScriptProcessor(4096, 1, 1);
    const silentGain = ctx.createGain();
    silentGain.gain.value = 0;
    processor.onaudioprocess = (e) => {
      const input = e.inputBuffer.getChannelData(0);
      let sumSq = 0;
      const ratio = ctx.sampleRate / 16000;
      const outLen = Math.floor(input.length / Math.max(1, ratio));
      const pcm = new Int16Array(outLen);
      for (let i = 0; i < outLen; i++) {
        const s = input[Math.min(input.length - 1, Math.floor(i * ratio))];
        sumSq += s * s;
        const c = Math.max(-1, Math.min(1, s));
        pcm[i] = c < 0 ? c * 0x8000 : c * 0x7fff;
      }
      handleMicFrameForLive(pcm.buffer, Math.sqrt(sumSq / Math.max(1, outLen)));
    };
    src.connect(processor);
    processor.connect(silentGain);
    silentGain.connect(ctx.destination);
    state.voiceModal.liveProcessor = processor;
  }

  async function startLevel2GeminiLiveBridge(sessionData, audioSetup) {
    state.voiceModal.level = 'level2';
    populateVoiceModalVoices(true);
    el.voiceEngineBadge.textContent = `Level 2 · Gemini Live Audio (${sessionData.model})`;
    setVoiceOrbState('thinking', 'Connecting Gemini Live...', 'Opening bidirectional PCM16 WebSocket...');

    const params = new URLSearchParams({
      model: sessionData.model || state.settings.liveModel,
      voice: state.voiceModal.selectedLiveVoice || 'Puck',
    });
    if (state.activeConversationId) {
      params.set('conversationId', state.activeConversationId);
    }

    const ws = new WebSocket(`${WS_BASE}${sessionData.wsPath}?${params.toString()}`);
    ws.binaryType = 'arraybuffer';
    state.voiceModal.liveWs = ws;
    let readyReceived = false;

    ws.onopen = async () => {
      try {
        await attachAudioCaptureNode(audioSetup);
      } catch (err) {
        appendVoiceTranscript('assistant', `Mic capture setup failed: ${err.message}`);
      }
    };

    ws.onmessage = async (evt) => {
      if (evt.data instanceof ArrayBuffer) {
        schedulePcm24kChunk(evt.data);
        return;
      }
      if (evt.data instanceof Blob) {
        schedulePcm24kChunk(await evt.data.arrayBuffer());
        return;
      }

      try {
        const msg = JSON.parse(evt.data);
        if (msg.type === 'ready') {
          readyReceived = true;
          setVoiceOrbState('listening', 'Listening (Gemini Live)', 'Speak naturally — continuous two-way audio active');
        } else if (msg.type === 'input_transcript') {
          state.voiceModal.userCaptionBuf += msg.text || '';
          el.voiceLiveCaption.textContent = `You: ${state.voiceModal.userCaptionBuf}`;
        } else if (msg.type === 'output_transcript') {
          state.voiceModal.assistantCaptionBuf += msg.text || '';
          if (state.voiceModal.orbState === 'speaking') {
            el.voiceLiveCaption.textContent = state.voiceModal.assistantCaptionBuf;
          }
        } else if (msg.type === 'interrupted') {
          stopLiveAudioPlayback();
          state.voiceModal.assistantCaptionBuf = '';
          setVoiceOrbState('listening', 'Listening (Gemini Live)', 'Interrupted — listening to you...');
        } else if (msg.type === 'turn_complete') {
          if (msg.userText) appendVoiceTranscript('user', msg.userText);
          else if (state.voiceModal.userCaptionBuf.trim()) appendVoiceTranscript('user', state.voiceModal.userCaptionBuf.trim());

          if (msg.assistantText) appendVoiceTranscript('assistant', msg.assistantText);
          else if (state.voiceModal.assistantCaptionBuf.trim()) appendVoiceTranscript('assistant', state.voiceModal.assistantCaptionBuf.trim());

          state.voiceModal.userCaptionBuf = '';
          state.voiceModal.assistantCaptionBuf = '';

          if (msg.conversationId) {
            state.activeConversationId = msg.conversationId;
            await refreshConversations(el.searchInput.value.trim()).catch(() => {});
            await loadConversation(msg.conversationId).catch(() => {});
          }
          if (state.voiceModal.activeSources.length === 0 && !state.voiceModal.muted) {
            setVoiceOrbState('listening', 'Listening (Gemini Live)', 'Speak naturally — listening continuously...');
          }
        } else if (msg.type === 'error') {
          appendVoiceTranscript('assistant', `Gemini Live unavailable: ${msg.error}`);
          ws.close();
          if (state.voiceModal.open) {
            startLevel1BrowserVoiceLoop('Gemini Live unavailable — fallback active');
          }
        }
      } catch {
        // Ignore malformed frame
      }
    };

    ws.onerror = () => {
      if (state.voiceModal.open && !readyReceived) {
        appendVoiceTranscript('assistant', 'Could not open Gemini Live WebSocket; switching to Level 1 Browser Voice.');
        startLevel1BrowserVoiceLoop('Level 1 Fallback');
      }
    };
  }

  function startLevel1BrowserVoiceLoop(badgeNote = null) {
    state.voiceModal.level = 'level1';
    populateVoiceModalVoices(false);
    el.voiceEngineBadge.textContent = badgeNote
      ? `Level 1 · Browser Voice + Gemini (${badgeNote})`
      : 'Level 1 · Browser SpeechRecognition + Gemini + SpeechSynthesis';

    if (!state.stt.supported) {
      setVoiceOrbState('idle', 'Mic Speech Unsupported', 'Use Chrome or Edge for Web Speech voice loop.');
      return;
    }

    const Ctor = window.SpeechRecognition || window.webkitSpeechRecognition;
    state.voiceModal.shouldListen = true;

    const listenTurn = () => {
      if (!state.voiceModal.open || !state.voiceModal.shouldListen || state.voiceModal.muted) return;
      const rec = new Ctor();
      rec.continuous = false;
      rec.interimResults = true;
      rec.lang = state.settings.voiceLanguage || 'en-US';
      state.voiceModal.recognition = rec;

      setVoiceOrbState('listening', 'Listening...', 'Ask your question aloud...');
      let capturedFinal = '';

      rec.onresult = (event) => {
        let interim = '';
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const piece = event.results[i][0]?.transcript || '';
          if (event.results[i].isFinal) capturedFinal += piece + ' ';
          else interim += piece;
        }
        el.voiceLiveCaption.textContent = (capturedFinal + interim).trim() || 'Listening...';
      };

      rec.onerror = (err) => {
        if (err.error === 'not-allowed') {
          setVoiceOrbState('idle', 'Mic Permission Denied', 'Allow microphone permission to talk.');
          state.voiceModal.shouldListen = false;
        }
      };

      rec.onend = async () => {
        const promptText = capturedFinal.trim();
        if (!state.voiceModal.open || !state.voiceModal.shouldListen) return;
        if (!promptText) {
          setTimeout(listenTurn, 200);
          return;
        }

        appendVoiceTranscript('user', promptText);
        setVoiceOrbState('thinking', 'Gemini is thinking...', promptText);

        try {
          const res = await apiRequest('/api/chat', {
            method: 'POST',
            body: JSON.stringify({
              conversationId: state.activeConversationId,
              message: promptText,
              model: state.settings.model,
              voiceMode: true,
            }),
          });
          if (res.conversation) {
            state.activeConversationId = res.conversation.id;
            state.messages = res.conversation.messages || [];
            el.activeChatTitle.textContent = res.conversation.title || 'Voice Chat';
            await refreshConversations(el.searchInput.value.trim());
            renderMessages();
          }

          const replyText = res.assistantMessage?.content || '';
          appendVoiceTranscript('assistant', replyText);

          if (!state.voiceModal.open) return;
          setVoiceOrbState('speaking', 'Speaking...', 'Tap Interrupt to speak immediately');
          speakOutLoud(replyText, null, () => {
            if (state.voiceModal.open && state.voiceModal.shouldListen && !state.voiceModal.muted) {
              listenTurn();
            }
          });
        } catch (err) {
          appendVoiceTranscript('assistant', `Error: ${err.message}`);
          setVoiceOrbState('idle', 'Gemini Error', err.message);
        }
      };

      try {
        rec.start();
      } catch {
        setTimeout(listenTurn, 300);
      }
    };

    listenTurn();
  }

  async function openVoiceConversationModal() {
    stopSttInput();
    stopSpeechSynthesis();
    initWaveformBars();
    el.voiceTranscript.innerHTML = '';
    state.voiceModal.userCaptionBuf = '';
    state.voiceModal.assistantCaptionBuf = '';
    el.voiceModal.classList.remove('hidden');
    state.voiceModal.open = true;
    state.voiceModal.muted = false;
    el.btnVoiceMute.textContent = 'Mute Mic';
    setVoiceOrbState('thinking', 'Initializing Voice...', 'Checking microphone and Gemini Live bridge...');

    let audioSetup = null;
    try {
      audioSetup = await initVoiceAudioGraph();
    } catch {
      setVoiceOrbState('idle', 'Mic Permission Required', 'Please allow microphone access in your browser.');
      return;
    }

    try {
      const session = await apiRequest('/api/voice/session', {
        method: 'POST',
        body: JSON.stringify({
          liveModel: state.settings.liveModel,
          voiceName: state.voiceModal.selectedLiveVoice,
        }),
      });

      if (session.activeLevel === 'unavailable') {
        el.voiceEngineBadge.textContent = 'Gemini API Key Required';
        setVoiceOrbState('idle', 'API Key Needed', session.reason);
        appendVoiceTranscript('assistant', session.reason);
        return;
      }

      if (session.liveSupported && session.wsPath) {
        await startLevel2GeminiLiveBridge(session, audioSetup);
      } else {
        startLevel1BrowserVoiceLoop();
      }
    } catch (err) {
      startLevel1BrowserVoiceLoop(err.message);
    }
  }

  function closeVoiceConversationModal() {
    state.voiceModal.open = false;
    state.voiceModal.shouldListen = false;
    stopSpeechSynthesis();
    stopLiveAudioPlayback();

    if (state.voiceModal.recognition) {
      try {
        state.voiceModal.recognition.onend = null;
        state.voiceModal.recognition.abort();
      } catch { /* ignore */ }
      state.voiceModal.recognition = null;
    }
    if (state.voiceModal.workletNode) {
      try { state.voiceModal.workletNode.disconnect(); } catch { /* ignore */ }
      state.voiceModal.workletNode = null;
    }
    if (state.voiceModal.liveProcessor) {
      try { state.voiceModal.liveProcessor.disconnect(); } catch { /* ignore */ }
      state.voiceModal.liveProcessor = null;
    }
    if (state.voiceModal.liveWs) {
      try {
        if (state.voiceModal.liveWs.readyState === WebSocket.OPEN) {
          state.voiceModal.liveWs.send(JSON.stringify({ type: 'end' }));
        }
        state.voiceModal.liveWs.close();
      } catch { /* ignore */ }
      state.voiceModal.liveWs = null;
    }
    if (state.voiceModal.analyserRaf) {
      cancelAnimationFrame(state.voiceModal.analyserRaf);
      state.voiceModal.analyserRaf = null;
    }
    if (state.voiceModal.mediaStream) {
      state.voiceModal.mediaStream.getTracks().forEach((t) => t.stop());
      state.voiceModal.mediaStream = null;
    }
    if (state.voiceModal.audioCtx && state.voiceModal.audioCtx.state !== 'closed') {
      state.voiceModal.audioCtx.close().catch(() => {});
      state.voiceModal.audioCtx = null;
    }
    el.voiceModal.classList.add('hidden');
  }

  /* -------------------- Settings Modal -------------------- */

  function populateModelSelects() {
    const fill = (selectEl, items, selectedVal) => {
      selectEl.innerHTML = '';
      (items || []).forEach((m) => {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.textContent = m.name || m.id;
        if (m.id === selectedVal) opt.selected = true;
        selectEl.appendChild(opt);
      });
    };
    fill(el.quickModelSelect, state.models.textModels, state.settings.model);
    fill(el.setModel, state.models.textModels, state.settings.model);
    fill(el.setLiveModel, state.models.liveModels, state.settings.liveModel);
  }

  function openSettingsModal() {
    populateModelSelects();
    populateVoiceLists();
    el.setSystemInstruction.value = state.settings.systemInstruction || DEFAULT_SYSTEM_INSTRUCTION;
    el.setVoiceEnabled.checked = Boolean(state.settings.voiceEnabled);
    el.setAutoplay.checked = Boolean(state.settings.autoPlayResponses);
    el.setVoiceLang.value = state.settings.voiceLanguage || 'en-US';
    el.setVoiceName.value = state.settings.voiceName || '';
    el.setSpeechRate.value = String(state.settings.speechRate || 1.0);
    el.setSpeedLabel.textContent = `${Number(state.settings.speechRate || 1.0).toFixed(2)}x`;
    el.setTheme.value = state.settings.theme || 'dark';
    el.setSidebarCollapsed.checked = Boolean(state.settings.sidebarCollapsed);
    el.testApiResult.classList.add('hidden');
    el.settingsModal.classList.remove('hidden');
  }

  async function saveSettingsFromModal() {
    const patch = {
      model: el.setModel.value,
      liveModel: el.setLiveModel.value,
      systemInstruction: el.setSystemInstruction.value.trim() || DEFAULT_SYSTEM_INSTRUCTION,
      voiceEnabled: el.setVoiceEnabled.checked,
      autoPlayResponses: el.setAutoplay.checked,
      voiceLanguage: el.setVoiceLang.value,
      voiceName: el.setVoiceName.value,
      speechRate: parseFloat(el.setSpeechRate.value),
      theme: el.setTheme.value,
      sidebarCollapsed: el.setSidebarCollapsed.checked,
    };
    const res = await apiRequest('/api/settings', { method: 'POST', body: JSON.stringify(patch) });
    state.settings = res.settings;
    state.apiStatus = res.apiStatus;
    applyTheme(state.settings.theme);
    applySidebarState();
    populateModelSelects();
    updateApiStatusPill();
    el.settingsModal.classList.add('hidden');
  }

  /* -------------------- Event Wiring & Init -------------------- */

  function bindEvents() {
    el.btnCollapseSidebar.onclick = async () => {
      state.settings.sidebarCollapsed = true;
      applySidebarState();
      await apiRequest('/api/settings', { method: 'POST', body: JSON.stringify({ sidebarCollapsed: true }) }).catch(() => {});
    };

    el.btnExpandSidebar.onclick = async () => {
      state.settings.sidebarCollapsed = !state.settings.sidebarCollapsed;
      applySidebarState();
      await apiRequest('/api/settings', {
        method: 'POST',
        body: JSON.stringify({ sidebarCollapsed: state.settings.sidebarCollapsed }),
      }).catch(() => {});
    };

    el.sidebarBackdrop.onclick = () => {
      state.settings.sidebarCollapsed = true;
      applySidebarState();
    };

    el.btnNewChat.onclick = startNewChatView;

    let searchTimer = null;
    el.searchInput.oninput = () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => refreshConversations(el.searchInput.value.trim()), 200);
    };

    el.quickModelSelect.onchange = async () => {
      state.settings.model = el.quickModelSelect.value;
      updateApiStatusPill();
      await apiRequest('/api/settings', { method: 'POST', body: JSON.stringify({ model: state.settings.model }) }).catch(() => {});
    };

    el.btnToggleTheme.onclick = async () => {
      state.settings.theme = state.settings.theme === 'dark' ? 'light' : 'dark';
      applyTheme(state.settings.theme);
      await apiRequest('/api/settings', { method: 'POST', body: JSON.stringify({ theme: state.settings.theme }) }).catch(() => {});
    };

    el.messageInput.oninput = autoResizeInput;
    el.messageInput.onkeydown = (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        if (!state.isStreaming && !state.isUploading) sendChatMessage();
      }
    };

    if (el.btnStopDoc) {
      el.btnStopDoc.onclick = () => {
        const key = getDraftKey();
        state.stoppedDocConvs[key] = true;
        renderActiveDocBar();
        showComposerBanner('Uploaded file finished for this conversation. Ask your next question normally!', false);
      };
    }
    el.btnClearInput.onclick = () => {
      el.messageInput.value = '';
      autoResizeInput();
      el.messageInput.focus();
    };

    // Paperclip menu + multi-file / image / audio upload controls
    el.btnAttach.onclick = (e) => {
      e.stopPropagation();
      el.attachMenu.classList.toggle('hidden');
    };
    document.addEventListener('click', (e) => {
      if (!el.attachMenu.classList.contains('hidden') && !el.attachMenu.contains(e.target) && !el.btnAttach.contains(e.target)) {
        el.attachMenu.classList.add('hidden');
      }
    });

    el.menuUploadDoc.onclick = () => {
      el.attachMenu.classList.add('hidden');
      el.fileDocInput.click();
    };
    el.menuUploadMulti.onclick = () => {
      el.attachMenu.classList.add('hidden');
      el.fileAnyInput.click();
    };
    el.menuBrowseFiles.onclick = () => {
      el.attachMenu.classList.add('hidden');
      el.fileImgInput.click();
    };
    if (el.menuUploadAudio) {
      el.menuUploadAudio.onclick = () => {
        el.attachMenu.classList.add('hidden');
        el.fileAudioInput.click();
      };
    }
    if (el.btnLiveWeb) {
      el.btnLiveWeb.onclick = () => {
        state.liveWeb = !state.liveWeb;
        el.btnLiveWeb.classList.toggle('active', state.liveWeb);
        el.btnLiveWeb.setAttribute('aria-pressed', String(state.liveWeb));
      };
    }
    el.btnAttachImage.onclick = () => el.fileImgInput.click();

    [el.fileDocInput, el.fileImgInput, el.fileAudioInput, el.fileAnyInput].filter(Boolean).forEach((inputEl) => {
      inputEl.onchange = () => {
        if (inputEl.files && inputEl.files.length > 0) {
          uploadFilesToBackend(inputEl.files);
          inputEl.value = '';
        }
      };
    });

    // Drag & Drop files/images anywhere on main chat area
    let dragCounter = 0;
    el.mainArea.addEventListener('dragenter', (e) => {
      e.preventDefault();
      dragCounter += 1;
      el.dropOverlay.classList.remove('hidden');
    });
    el.mainArea.addEventListener('dragover', (e) => e.preventDefault());
    el.mainArea.addEventListener('dragleave', (e) => {
      e.preventDefault();
      dragCounter = Math.max(0, dragCounter - 1);
      if (dragCounter === 0) el.dropOverlay.classList.add('hidden');
    });
    el.mainArea.addEventListener('drop', (e) => {
      e.preventDefault();
      dragCounter = 0;
      el.dropOverlay.classList.add('hidden');
      if (e.dataTransfer?.files?.length) {
        uploadFilesToBackend(e.dataTransfer.files);
      }
    });

    // Clipboard Image Paste (Ctrl+V screenshots)
    document.addEventListener('paste', (e) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      const pastedFiles = [];
      for (const item of items) {
        if (item.kind === 'file') {
          const f = item.getAsFile();
          if (f) pastedFiles.push(f);
        }
      }
      if (pastedFiles.length > 0) {
        e.preventDefault();
        uploadFilesToBackend(pastedFiles);
      }
    });

    // Image Lightbox close
    el.btnCloseLightbox.onclick = () => el.imageLightbox.classList.add('hidden');
    el.imageLightbox.onclick = (e) => {
      if (e.target === el.imageLightbox) el.imageLightbox.classList.add('hidden');
    };

    el.btnSend.onclick = () => sendChatMessage();
    el.btnStopGen.onclick = () => {
      if (state.abortController) state.abortController.abort();
    };

    el.btnMicStt.onclick = toggleSttInput;
    el.btnStartVoiceChat.onclick = openVoiceConversationModal;
    el.btnVoiceModeMini.onclick = openVoiceConversationModal;
    el.btnEndVoice.onclick = closeVoiceConversationModal;

    el.btnVoiceMute.onclick = () => {
      state.voiceModal.muted = !state.voiceModal.muted;
      el.btnVoiceMute.textContent = state.voiceModal.muted ? 'Unmute Mic' : 'Mute Mic';
      if (state.voiceModal.muted) {
        if (state.voiceModal.recognition) {
          try { state.voiceModal.recognition.stop(); } catch { /* ignore */ }
        }
        setVoiceOrbState('idle', 'Microphone Muted', 'Click Unmute Mic to continue speaking');
      } else if (state.voiceModal.level === 'level1') {
        startLevel1BrowserVoiceLoop();
      } else {
        setVoiceOrbState('listening', 'Listening (Gemini Live)', 'Speak naturally...');
      }
    };

    el.btnVoiceInterrupt.onclick = () => {
      stopSpeechSynthesis();
      stopLiveAudioPlayback();
      if (state.voiceModal.level === 'level1') {
        state.voiceModal.muted = false;
        el.btnVoiceMute.textContent = 'Mute Mic';
        startLevel1BrowserVoiceLoop();
      } else {
        state.voiceModal.muted = false;
        el.btnVoiceMute.textContent = 'Mute Mic';
        setVoiceOrbState('listening', 'Listening (Gemini Live)', 'Interrupted — speak now...');
      }
    };

    el.voiceModalSelect.onchange = () => {
      if (state.voiceModal.level === 'level2') {
        state.voiceModal.selectedLiveVoice = el.voiceModalSelect.value;
        // Reconnect live bridge cleanly if user switches Gemini Live voice mid-session
        if (state.voiceModal.open) {
          closeVoiceConversationModal();
          openVoiceConversationModal();
        }
      } else {
        state.settings.voiceName = el.voiceModalSelect.value;
      }
    };

    el.voiceSpeedSlider.oninput = () => {
      state.settings.speechRate = parseFloat(el.voiceSpeedSlider.value);
      el.voiceSpeedVal.textContent = `${state.settings.speechRate.toFixed(2)}x`;
    };
    el.voiceVolSlider.oninput = () => {
      state.settings.speechVolume = parseFloat(el.voiceVolSlider.value);
      el.voiceVolVal.textContent = `${Math.round(state.settings.speechVolume * 100)}%`;
    };

    el.btnOpenSettings.onclick = openSettingsModal;
    el.btnTopbarSettings.onclick = openSettingsModal;
    el.btnCloseSettings.onclick = () => el.settingsModal.classList.add('hidden');
    el.btnCancelSettings.onclick = () => el.settingsModal.classList.add('hidden');
    el.btnSaveSettings.onclick = saveSettingsFromModal;
    el.btnResetSystem.onclick = () => (el.setSystemInstruction.value = DEFAULT_SYSTEM_INSTRUCTION);
    el.setSpeechRate.oninput = () => {
      el.setSpeedLabel.textContent = `${parseFloat(el.setSpeechRate.value).toFixed(2)}x`;
    };

    el.btnTestApi.onclick = async () => {
      el.testApiResult.className = 'test-api-result';
      el.testApiResult.textContent = 'Testing live Gemini API connection...';
      el.testApiResult.classList.remove('hidden');
      try {
        const res = await apiRequest('/api/settings/test', {
          method: 'POST',
          body: JSON.stringify({ model: el.setModel.value }),
        });
        el.testApiResult.classList.add('ok');
        el.testApiResult.textContent = `Connected to ${res.model} (Key ${res.maskedKey}) · Reply: "${res.reply}"`;
        state.apiStatus = { configured: true, maskedKey: res.maskedKey };
        updateApiStatusPill();
      } catch (err) {
        el.testApiResult.classList.add('err');
        el.testApiResult.textContent = err.message;
      }
    };

    if ('speechSynthesis' in window) {
      window.speechSynthesis.onvoiceschanged = populateVoiceLists;
    }
    window.addEventListener('resize', applySidebarState);
  }

  async function init() {
    renderSuggestions();
    bindEvents();
    autoResizeInput();

    try {
      const [health, models, settingsRes, convRes] = await Promise.all([
        apiRequest('/api/health'),
        apiRequest('/api/models'),
        apiRequest('/api/settings'),
        apiRequest('/api/conversations'),
      ]);

      state.models = models;
      state.settings = { ...state.settings, ...(settingsRes.settings || {}) };
      state.apiStatus = settingsRes.apiStatus || {
        configured: Boolean(health.apiKeyConfigured),
        maskedKey: health.maskedKey || 'Not configured',
      };
      state.conversations = convRes.conversations || [];

      applyTheme(state.settings.theme);
      applySidebarState();
      populateModelSelects();
      populateVoiceLists();
      updateApiStatusPill();
      renderConversations();
      renderMessages();

      const urlChatId = new URLSearchParams(window.location.search).get('chat');
      if (urlChatId) {
        await loadConversation(urlChatId).catch(() => {});
      }

      el.voiceSpeedSlider.value = String(state.settings.speechRate || 1.0);
      el.voiceSpeedVal.textContent = `${Number(state.settings.speechRate || 1.0).toFixed(2)}x`;
    } catch (err) {
      el.apiStatusPill.className = 'api-status-pill status-error';
      el.apiStatusText.textContent = 'Backend Disconnected';
      showComposerBanner(`Could not connect to Flask backend (${err.message}). Ensure backend/app.py is running.`);
    }
  }

  init();
})();
