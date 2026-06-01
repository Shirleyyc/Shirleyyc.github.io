#pragma once

#include <deque>
#include <map>
#include <string>
#include <vector>

#include "credit.hpp"
#include "flit.hpp"
#include "ucie.hpp"

class D2DRxEngine {
public:
  D2DRxEngine(const std::string & owner_name, int num_classes, int num_vcs,
              int router_vc_capacity, int ucie_rxq_size,
              int ucie_deserialize_cycles, const std::vector<int> & ucie_unpack_delay_by_class,
              int serdes_ratio, const std::vector<int> & class_priority,
              const std::vector<int> & high_watermark,
              const std::vector<int> & low_watermark,
              int reinject_interval, double reinject_rate);
  ~D2DRxEngine();

  void SetOwnerName(const std::string & owner_name);
  void AcceptRemoteBeat(UciePhyBeat * beat);
  void AcceptLocalCredit(Credit * credit);
  void AdvanceDeserialize();
  Flit * TryPopLocalFlit();

  int CurrentRxBufferOccupancy() const;
  int CurrentFreeSlots() const;
  std::vector<int> CurrentFreeSlotsByClass() const;
  std::vector<int> CurrentReadyByClass() const;
  std::vector<int> CurrentRxqOccupancyByClass() const;
  std::vector<int> CurrentReleaseCountByClass() const;
  std::vector<int> CurrentFrontendStallByClass() const;
  std::vector<int> CurrentDemuxBlockedByClass() const;
  std::vector<int> CurrentHolBlockedByClass() const;
  void UpdateReadyState(const std::string & adapter_name, int feedback_delay);

private:
  struct DeserializeEntry {
    UcieFlit * flit;
    int ready_time;
  };

  struct BeatReassemblyState {
    UcieFlit * flit;
    int beats_received;
    int beat_count;

    BeatReassemblyState() : flit(0), beats_received(0), beat_count(0) {}
  };

  struct RxBufferEntry {
    UcieFlit * flit;
    int ready_time;
  };

  std::string _owner_name;
  int _num_classes;
  int _num_vcs;
  int _ucie_rxq_size;
  int _ucie_deserialize_cycles;
  std::vector<int> _ucie_unpack_delay_by_class;
  int _serdes_ratio;
  int _rr_next_reinject_class;
  int _rr_next_local_vc;
  int _ucie_reinject_interval;
  int _next_reinject_time;
  double _ucie_reinject_rate;
  double _reinject_tokens;
  int _last_reinject_token_time;
  bool _wait_for_tail_credit;
  int _router_vc_capacity;
  std::vector<int> _class_priority;
  std::vector<int> _rxq_high_watermark;
  std::vector<int> _rxq_low_watermark;
  std::vector<int> _class_ready;
  std::vector<int> _ready_off_start_time;
  std::vector<int> _overshoot_after_ready_off;
  std::vector<int> _max_overshoot_after_ready_off;
  std::vector<int> _rxq_release_count;
  std::vector<int> _rx_frontend_stall_cycles;
  std::vector<int> _demux_blocked_cycles;
  std::vector<int> _hol_blocked_cycles;
  std::vector<int> _local_rx_vc_credits;
  std::vector<int> _local_vc_owner_pid;
  std::vector<bool> _local_vc_tail_sent;
  std::map<int, int> _packet_local_vc;
  BeatReassemblyState _reassembly;
  std::deque<DeserializeEntry> _deserialize_queue;
  std::vector<std::deque<RxBufferEntry> > _rxq;

  void _FreeInternalState();
  int _RxqOccupancy(int cl) const;
  int _PendingRxqOccupancy(int cl) const;
  int _ReservedRxqOccupancy(int cl) const;
  int _SelectReinjectClass() const;
  bool _CanReinjectFrontFlit(const Flit * flit) const;
  void _LocalInputVcRangeForFlit(const Flit * flit, int * vc_start, int * vc_end) const;
  int _SelectLocalInputVcForHead(const Flit * flit) const;
  int _ResolveLocalInputVc(Flit * flit);
  void _ReleaseLocalInputVcIfDone(const Flit * flit, int local_vc);
};
