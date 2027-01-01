/** Explains a failed photo in plain words. The code comes from the server. */
export function captureFailure(code: string | null) {
  switch (code) {
    case "camera_unreachable":
      return "The camera did not respond to the encrypted connection. Restart the camera and try again.";
    case "camera_identity_mismatch":
      return "This address belongs to a different camera setup.";
    case "camera_key_rejected":
      return "The camera rejected the saved key. Install firmware from this setup.";
    case "camera_invalid_jpeg":
      return "The camera connected but sent an invalid JPEG.";
    case "capture_deadline":
      return "The camera did not finish the photo request in time. Check its connection and try again.";
    case "photo_disconnected":
      return "The camera connection closed before a complete photo arrived. Check Wi-Fi and retry.";
    case "photo_timeout":
      return "The camera connected but did not send a complete photo.";
    case "lit_photo_timeout":
      return "The camera did not send a complete lit photo before its light switched off.";
    case "light_capture_failed":
      return "The camera light could not be controlled. Check the installed firmware and light settings.";
    case "camera_network_denied":
      return "The app is not allowed to use this camera yet. Try again to allow it.";
    default:
      return "Capture failed. Check camera power and Wi-Fi.";
  }
}
