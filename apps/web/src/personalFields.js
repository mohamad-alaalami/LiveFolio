export const personalFields = {
  Profile: [
    { key: 'name', label: 'Display name', limit: 100 },
    { key: 'title', label: 'Professional title', limit: 120 },
  ],
  About: [{ key: 'about', label: 'Short bio', limit: 500, multiline: true }],
  Links: [
    { key: 'email', label: 'Contact email (optional)', limit: 254, type: 'email' },
    { key: 'website', label: 'Personal site (optional)', limit: 2048, type: 'url' },
    { key: 'github', label: 'GitHub profile (optional)', limit: 2048, type: 'url' },
    { key: 'linkedin', label: 'LinkedIn profile (optional)', limit: 2048, type: 'url' },
  ],
};

export function fieldError(field, input) {
  const value = input.trim();
  if (input.length > field.limit) return `Use ${field.limit} characters or fewer.`;
  if (!value) return '';
  if (field.type === 'email' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
    return 'Enter an email address like name@example.com.';
  }
  if (field.type === 'url') {
    try {
      const url = new URL(value);
      if (/^https?:\/\//i.test(value) && ['https:', 'http:'].includes(url.protocol) &&
          !url.username && !url.password) return '';
    } catch {
      // Use the same message for missing and malformed URLs.
    }
    return 'Enter a full link starting with https:// or http://.';
  }
  return '';
}

export function portraitError(file) {
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
    return 'Choose a JPEG, PNG, or WebP image.';
  }
  if (!file.size || file.size > 5 * 1024 * 1024) return 'Choose an image between 1 byte and 5 MB.';
  return '';
}
