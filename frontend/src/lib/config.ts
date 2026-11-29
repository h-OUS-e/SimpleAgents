// Holds where the backend serves its HTTP routes
export const backend_url = 'http://localhost:8000';

// Holds where the backend serves its connection endpoint
export const connection_url = 'ws://localhost:8000/connection';

// Bounds the wait between reconnection attempts, which doubles after each failure
export const first_reconnect_delay_milliseconds = 500;
export const longest_reconnect_delay_milliseconds = 8000;
