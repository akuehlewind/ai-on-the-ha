#pragma once
#include <cstddef>
// Same contract as Mbed TLS: the output is terminated and `written` excludes the terminator.
inline int mbedtls_base64_encode(unsigned char *output, size_t capacity, size_t *written,
                                 const unsigned char *input, size_t length) {
  static constexpr char ALPHABET[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  *written = (length + 2) / 3 * 4;
  if (capacity < *written + 1)
    return -0x002A;
  for (size_t i = 0; i < length; i += 3) {
    const size_t left = length - i;
    const unsigned bits = input[i] << 16 | (left > 1 ? input[i + 1] << 8 : 0) | (left > 2 ? input[i + 2] : 0);
    *output++ = ALPHABET[bits >> 18];
    *output++ = ALPHABET[bits >> 12 & 63];
    *output++ = left > 1 ? ALPHABET[bits >> 6 & 63] : '=';
    *output++ = left > 2 ? ALPHABET[bits & 63] : '=';
  }
  *output = 0;
  return 0;
}
