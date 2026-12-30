#pragma once
// The simulated sensor has no clock.
enum { LEDC_LOW_SPEED_MODE, LEDC_TIMER_0 };
inline int ledc_timer_pause(int, int) { return 0; }
inline int ledc_timer_resume(int, int) { return 0; }
