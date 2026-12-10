### Fixed
- phlo: logging could deadlock when one thread's log record made the hook bus discover plugins while another thread
  registering plugins logged; the log router no longer holds its handler lock while it dispatches
