import { HttpErrorResponse } from '@angular/common/http';

export function apiErrorMessage(error: unknown): string {
  if (error instanceof HttpErrorResponse) {
    const detail: unknown = error.error?.detail;
    if (typeof detail === 'string') {
      return detail;
    }
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item: unknown) =>
          typeof item === 'object' && item !== null && 'msg' in item
            ? String(item.msg)
            : null
        )
        .filter((message): message is string => message !== null);
      if (messages.length) {
        return messages.join(' ');
      }
    }
    if (error.status === 0) {
      return 'The API is unavailable. Check that the backend is running and try again.';
    }
    if (error.status >= 500) {
      return 'The service could not complete that request. Please try again.';
    }
  }
  return 'Something went wrong. Please try again.';
}
