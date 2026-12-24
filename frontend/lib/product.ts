/** Working name, not checked for trademarks. Change it here only. */
export const PRODUCT_NAME = "Colophon";

/** Sample content is available only when the server is started with DESIGN_PREVIEW=1. */
export const isDesignPreview = () => process.env.DESIGN_PREVIEW === "1";

/** The API has the same limit (COLOPHON_MAX_UPLOAD_BYTES). This one only answers faster. */
export const MAX_UPLOAD_MB = 50;
export const FILE_TYPES = [".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".csv"];
