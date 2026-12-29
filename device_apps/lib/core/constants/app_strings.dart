/// All user-facing strings. Use these in widgets — no hardcoded strings.
/// Will be migrated to ARB files when i18n is added.
abstract final class AppStrings {
  static const String appName = 'Hiro';

  // Navigation labels
  static const String navChannels = 'Channels';
  static const String navSettings = 'Settings';
  static const String navAppLogs = 'App logs';
  static const String appLogsSubtitle = 'Errors and diagnostic output';

  // Placeholder text (Foundation phase)
  static const String channelsPlaceholder = 'Channels — coming in Chat phase';
  static const String settingsPlaceholder = 'Settings — coming later';
  static const String onboardingPlaceholder =
      'Onboarding — coming in Identity phase';

  // Common actions
  static const String retry = 'Retry';
  static const String cancel = 'Cancel';
  static const String confirm = 'Confirm';
  static const String close = 'Close';

  // Onboarding — paste / QR
  static const String pastePairingObject = 'Paste connection info';
  static const String pasteClipboardEmpty = 'Nothing found in clipboard';
  static const String pasteInvalidJson =
      'Clipboard does not contain a valid pairing object';
  static const String qrScanButton = 'Scan QR Code';
  static const String qrScanTitle = 'Scan QR Code';
  static const String qrInvalidJson =
      'QR code does not contain a valid pairing object';
  static const String pairingExpiresIn = 'Expires in';
  static const String pairingExpired = 'Expired';

  // Settings — disconnect
  static const String disconnectFromGateway = 'Disconnect from gateway';
  static const String disconnectConfirmTitle = 'Disconnect?';
  static const String disconnectConfirmBody =
      'This device stops being paired with Hiro. Keep your chats on this device, or remove them?';
  static const String disconnectKeepChats = 'Keep chats';
  static const String disconnectRemoveChats = 'Remove chats';

  // Pair again (the core refused this device)
  static const String pairAgainBody =
      'This device is no longer paired with Hiro.';
  static const String pairAgainAction = 'Pair again';

  // What a message's tick says to a screen reader
  static const String statusSending = 'Sending';
  static const String statusSent = 'Sent';
  static const String statusDelivered = 'Delivered';
  static const String statusRead = 'Read';
  static const String statusFailed = 'Not sent';

  // Update the app (the core refused this app as too old)
  static const String updateAppBody =
      'This app is older than your Hiro. Update the app to keep chatting.';
  static const String updateAppAction = 'Update the app';
  static const String updateAppStatus = 'Update the app';

  // Chat — input bar
  static const String chatInputHint = 'Type a message\u2026';
  static const String chatConnecting = 'Connecting to gateway\u2026';
  static const String slideToCancelRecording = 'Slide to cancel';

  // Chat — mic permission
  static const String micPermissionDialogTitle = 'Microphone Access';
  static const String micPermissionDialogBody =
      'Voice messages require microphone access. Tap Continue to allow.';
  static const String micPermissionDialogContinue = 'Continue';
  static const String micPermissionDialogNotNow = 'Not Now';
  static const String micPermissionDialogOpenSettings = 'Open Settings';
  static const String micPermissionDenied =
      'Microphone access was denied. You can grant it in Settings.';
  static const String micPermissionDeniedWeb =
      'Microphone access was blocked. Click the lock icon in your browser\u2019s address bar to allow it.';
  static const String noMicrophoneDetected =
      'No microphone was detected on this device.';

  // Chat — recording errors
  static const String recordingStartError = 'Could not start recording';

  // Chat — send errors
  static const String messageSendFailed = 'Failed to send message';
  static const String audioSendFailed = 'Failed to send audio';

  // Chat — replying to a message and putting an emoji on it
  static const String reply = 'Reply';
  static const String cancelReply = 'Cancel the reply';
  static const String moreEmojis = 'More emojis';
  static const String takeEmojiOff = 'Take it off';
  static const String emojiFailed = 'The emoji was not saved';
  static const String notConnected = 'Hiro can\u2019t be reached now.';
  static const String you = 'You';
  static const String voiceMessage = 'Voice message';
  static const String goToLastMessage = 'Go to the last message';

  // Chat — audio bubble
  static const String transcriptLabel = 'Transcript';
  static const String viewMessage = 'View message';

  // Chat — voice messages
  static const String voiceMessagesUnavailable =
      'Voice messages are currently unavailable for this chat.';

  // Chat — unsupported content
  static const String unsupportedContent = 'Unsupported content';

  // Chat — header / per-channel settings
  static const String chatChannelSettingsTitle = 'Chat settings';
  static const String chatCharacterFallback = 'Character';
  static const String gatewayConnected = 'Connected';
  static const String gatewayDisconnected = 'Disconnected';
  static const String gatewayConnecting = 'Connecting…';
  static const String reloadConversationsTitle = 'Reload conversations';

  /// Bulk clear (server-side) — same semantics as Admin **Clear messages**.
  static const String clearChannelMessagesTitle = 'Clear all messages';
  static const String clearChannelMessagesSubtitle =
      'Deletes every message on the server for this channel. Devices update on the next channel sync.';
  static const String clearChannelMessagesConfirmTitle = 'Clear all messages?';
  static const String clearChannelMessagesConfirmBody =
      'This removes the full conversation history on the server for this channel. '
      'The channel itself stays.';
  static const String clearChannelMessagesConfirmAction = 'Clear';
  static const String clearChannelMessagesDisconnected =
      'Connect to the gateway to clear messages.';
  static const String clearChannelMessagesNoServerId =
      'Still loading channels from the gateway. Wait a moment and try again.';
  static const String clearChannelMessagesSuccess = 'Messages cleared.';
  static const String clearChannelMessagesFailed = 'Could not clear messages';

  // Chat — channel info
  static const String channelInfoTitle = 'Channel info';
  static const String channelPhotoCaption = 'Channel';
  static const String characterPhotoCaption = 'Character';
  static const String noChannelImageYet =
      'No channel image on this device yet.';
  static const String descriptionHeading = 'Description';
  static const String noDescriptionBody =
      'No description was provided for this channel.';
  static const String capabilitiesSectionTitle = 'Capabilities';
  static const String capabilitiesYouSend = 'You can send';
  static const String capabilitiesAssistantSends = 'Assistant can send';
  static const String modalitiesNoneListed = 'None';
  static const String detailsSectionTitle = 'Details';
  static const String labelChannelId = 'Channel ID';
  static const String labelCharacterId = 'Character ID';
  static const String labelLastMessageAt = 'Last message';
  static const String labelServerId = 'Server row ID';
  static const String labelThumbnailMtime = 'Thumbnail revision (mtime ns)';
  static const String channelNotFoundBody =
      'This channel is no longer in the list. Go back to channels.';

  // Errors
  static const String errorGeneric = 'Something went wrong. Please try again.';
  static const String errorNetwork = 'Network error. Check your connection.';
  static const String errorAuth = 'Authentication failed.';
}
