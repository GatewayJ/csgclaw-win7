import { app } from "electron";
import type {
  DesktopUpdateChannel,
  DesktopUpdateStatus,
} from "../shared/desktopBridge.types";
import { inferDesktopUpdateChannel } from "../shared/releaseVersion";

// This branch builds the Win7 distribution. Never request ordinary release/beta
// feeds or launch an installer that would replace it with a modern runtime.
export class DesktopUpdater {
  private readonly status: DesktopUpdateStatus;

  constructor(
    private readonly publishStatus: (status: DesktopUpdateStatus) => void,
    _beforeInstall: () => Promise<void>,
    _notifyCleanupUnavailable: () => void,
    version = app.getVersion(),
  ) {
    this.status = {
      state: "unsupported",
      channel: inferDesktopUpdateChannel(version),
      currentVersion: version,
      message:
        "Automatic updates are disabled in the Windows 7 compatibility build.",
    };
  }

  currentStatus(): DesktopUpdateStatus {
    return { ...this.status };
  }

  startBackgroundChecks(): void {
    this.publishStatus(this.currentStatus());
  }

  stopBackgroundChecks(): void {
    // No timers, network requests, or update processes are created.
  }

  async setChannel(_channel: DesktopUpdateChannel): Promise<void> {
    this.publishStatus(this.currentStatus());
  }

  async checkForUpdates(): Promise<void> {
    this.publishStatus(this.currentStatus());
  }

  onRendererReady(): void {
    // The Win7 installer owns its files and does not use Squirrel storage.
  }

  async getUpdateStorage(): Promise<null> {
    return null;
  }

  async cleanUpdateStorage(_kind: "versions" | "cache"): Promise<void> {
    throw new Error(this.status.message);
  }

  async installDownloadedUpdate(_keepPrevious = true): Promise<void> {
    throw new Error(this.status.message);
  }
}
