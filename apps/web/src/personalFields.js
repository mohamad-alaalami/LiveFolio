export const personalFields = {
  Profile: [
    { key: 'name', label: 'Display name', limit: 100 },
    { key: 'title', label: 'Professional title', limit: 120 },
  ],
  About: [{ key: 'about', label: 'Short bio', limit: 500, multiline: true }],
  Links: [
    { key: 'email', label: 'Contact email (optional)', limit: 254, type: 'email' },
    { key: 'github', label: 'GitHub username (optional)', limit: 2048, prefix: 'https://github.com/' },
    { key: 'linkedin', label: 'LinkedIn username (optional)', limit: 2048, prefix: 'https://www.linkedin.com/in/' },
  ],
};

// The draft stores the full profile link; the editor shows only the username.
// Also accepts a pasted profile link and keeps just the username.
export function username(input) {
  return input.trim().replace(/^(https?:\/\/)?([\w-]+\.)?(github\.com|linkedin\.com\/in)\//i, '').replace(/\/+$/, '');
}

export function fieldError(field, input) {
  const value = input.trim();
  if (input.length > field.limit) return `Use ${field.limit} characters or fewer.`;
  if (!value) return '';
  if (field.prefix) {
    return /^[A-Za-z0-9_-]+$/.test(username(value)) ? '' : 'Enter just your username, like ada-lovelace.';
  }
  if (field.type === 'email' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
    return 'Enter an email address like name@example.com.';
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
