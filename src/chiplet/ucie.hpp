#pragma once

#include <string>
#include <vector>
#include <deque>
#include <queue>

#include "channel.hpp"
#include "flit.hpp"

class UcieFlit {
public:
  explicit UcieFlit(int source_router = -1, int dest_router = -1);

  void AddPayload(Flit * flit);
  bool Empty() const;
  Flit * Front() const;
  Flit * PayloadAt(int index) const;
  void PopFront();
  int PayloadSize() const;
  int OriginalPayloadSize() const;
  std::string PayloadDebugString() const;

  int source_router;
  int dest_router;
  int id;
  int source_chiplet;
  int dest_chiplet;
  int cl;
  int padding_flits;
  int pack_accumulator_entry_time;
  int pack_emit_time;
  int scheduler_enqueue_time;
  int scheduler_grant_time;
  int phy_entry_time;
  int rx_reassembly_entry_time;
  int rx_reassembly_output_time;
  int rxq_enqueue_time;
  int rxq_dequeue_time;
  int first_enqueue_time;
  int pack_start_time;
  int serialize_start_time;
  int serialize_done_time;
  int send_time;
  int channel_arrive_time;
  int deserialize_done_time;
  int unpack_done_time;
  bool watch;

private:
  std::vector<Flit *> _payload;
  int _front;
};

class UciePhyBeat {
public:
  UciePhyBeat(UcieFlit * parent_flit = 0, int beat_index = 0, int beat_count = 1);

  bool IsHead() const;
  bool IsTail() const;

  UcieFlit * parent_flit;
  int beat_index;
  int beat_count;
};

class UcieFlowControl {
public:
  explicit UcieFlowControl(bool valid_window = true, int free_slots = 0);
  UcieFlowControl(bool valid_window, int free_slots,
                  const std::vector<int> & class_ready,
                  const std::vector<int> & free_slots_by_class);

  bool valid_window;
  int free_slots;
  std::vector<int> class_ready;
  std::vector<int> free_slots_by_class;
};

class UciePhyBeatChannel : public TimedModule {
public:
  UciePhyBeatChannel(Module * parent, const std::string & name);
  virtual ~UciePhyBeatChannel();

  void SetLatency(int cycles);
  int GetLatency() const { return _delay; }

  void SetLaneWidth(double beats_per_cycle);
  double GetLaneWidth() const { return _beats_per_cycle; }

  void Send(UciePhyBeat * data);
  UciePhyBeat * Receive();

  void ReadInputs() override;
  void Evaluate() override {}
  void WriteOutputs() override;

private:
  int _delay;
  double _beats_per_cycle;
  double _lane_budget;
  std::deque<UciePhyBeat *> _input_queue;
  std::deque<UciePhyBeat *> _output_queue;
  std::queue<std::pair<int, UciePhyBeat *> > _wait_queue;

  void _FreeInternalState();
};

typedef Channel<UcieFlowControl> UcieFlowControlChannel;
