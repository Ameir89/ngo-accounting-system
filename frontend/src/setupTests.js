// frontend/src/setupTests.js - loaded by react-scripts test before every test file.
import '@testing-library/jest-dom';
import { TextDecoder, TextEncoder } from 'util';

// react-router 7 needs TextEncoder, which the jsdom of Jest 27 (react-scripts 5) does not provide.
if (typeof global.TextEncoder === 'undefined') {
  global.TextEncoder = TextEncoder;
  global.TextDecoder = TextDecoder;
}
