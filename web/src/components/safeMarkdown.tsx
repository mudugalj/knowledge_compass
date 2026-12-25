// Model output and document text are untrusted: an image in Markdown would make the browser fetch any URL
// (a way to leak data after a prompt injection, and this app is meant to stay offline). Images become text.
import type { Components } from "react-markdown";

export const blockedImage: Components["img"] = ({ alt, src }) => (
  <span className="blocked-image" title={typeof src === "string" ? `Not loaded: ${src}` : "Image not loaded"}>
    [image not loaded{alt ? `: ${alt}` : ""}]
  </span>
);

export const safeComponents: Components = { img: blockedImage };
