/**
 * Attaching a file: the controller's side, mixed into `Controller`
 * (`controller.js`). Each method runs with `this` as the controller.
 *
 * The exchange is the bridge's (`docs/design/design-client-protocol.md`):
 * offer the file, wait to be given an id, then send the bytes as binary
 * frames. Nothing is read off the disk until the bridge has said yes, so a
 * file it will not take costs one frame.
 *
 * The shell hands in a file-like object — a name, a size, and `slice()` — so
 * this works for a browser `File`, a pasted clipboard item and an Obsidian
 * vault note alike, and so the core still touches no host API.
 */

import { attachmentProblem, readyAttachments } from "./attachments.js";
import { ATTACHMENT_FAILED } from "./errors.js";

/** What a dropped connection does to an upload in flight. */
const LOST = "The connection dropped, so that file did not finish. Attach it again.";

export const ATTACHMENT_CONTROLS = {
  /**
   * Offer a file for the next turn.
   *
   * @param {{name: string, size: number, directory?: boolean, slice: Function}} file
   *   The file the shell picked.
   */
  async attachFile(file) {
    // The size the user offered, never the file's name.
    this.log("info", "web.ui.file.attached", { bytes: file.size });
    if (!this.state.capabilities.attachments) {
      this.log("warn", "web.app.attachment.unsupported", { bytes: file.size });
      return;
    }
    const problem = attachmentProblem(file, this.state.attachments, {
      maxBytes: this.state.attachmentLimit,
    });
    if (problem !== null) {
      this.dispatch({ type: "error.raised", error: { ...ATTACHMENT_FAILED, message: problem } });
      return;
    }
    const ref = this.newRef();
    this.pending.set(ref, file);
    this.dispatch({ type: "attachment.offered", ref, name: file.name, bytes: file.size });
    this.log("info", "web.app.attachment.offered", { bytes: file.size });
    if (!this.transport.send("attachment.offer", { ref, name: file.name, bytes: file.size })) {
      this.failUpload(ref, LOST);
    }
  },

  /** Take one out of the tray. An upload in flight is simply abandoned. */
  removeAttachment(ref) {
    this.pending.delete(ref);
    this.dispatch({ type: "attachment.removed", ref });
  },

  /**
   * The bridge gave the file an id: send its bytes.
   *
   * The upload is kept in `uploads` so a test (and `beforeUnload`) can tell
   * whether it is still going; it is never awaited by the caller, because the
   * user carries on typing while it uploads.
   */
  onAttachmentAccepted({ ref, id, chunk_bytes: chunkBytes }) {
    const file = this.pending.get(ref);
    if (file === undefined) return; // removed while the answer was in flight
    this.uploads.set(ref, this.sendAttachmentBytes(ref, id, file, chunkBytes).finally(() => this.uploads.delete(ref)));
  },

  /** Read `file` a chunk at a time and send each as a binary frame. */
  async sendAttachmentBytes(ref, id, file, chunkBytes) {
    let seq = 0;
    let sent = 0;
    do {
      const to = Math.min(sent + chunkBytes, file.size);
      const bytes = await file.slice(sent, to).bytes();
      const final = to >= file.size;
      if (!this.pending.has(ref)) return; // removed mid-upload
      if (!this.transport.sendAttachment({ id, seq, final }, bytes)) {
        this.failUpload(ref, LOST);
        return;
      }
      seq += 1;
      sent = to;
      this.dispatch({ type: "attachment.progress", ref, sent });
    } while (sent < file.size);
  },

  /** Let go of every file held for an upload; the tray is being emptied. */
  forgetPendingUploads() {
    this.pending.clear();
  },

  /** Mark an upload as not going to finish, and stop holding its file. */
  failUpload(ref, problem) {
    this.pending.delete(ref);
    this.dispatch({ type: "attachment.failed", ref, problem });
  },

  /**
   * A connection that is no longer open ends every upload in flight.
   *
   * The bridge keeps a half-written file until the session ends, but this
   * client can never finish one: the id was issued for a connection that is
   * gone, and a chip that sits at 60% forever is worse than one that says so.
   */
  failUploadsInFlight() {
    for (const one of this.state.attachments) {
      if (one.status === "offering" || one.status === "sending") this.failUpload(one.ref, LOST);
    }
  },

  /** The stored attachments' ids, for a turn starting now. */
  readyAttachmentIds() {
    return readyAttachments(this.state.attachments);
  },
};
