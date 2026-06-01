#pragma once

#include <deque>
#include <queue>
#include <string>
#include <vector>

#include "credit.hpp"
#include "flit.hpp"
#include "ucie.hpp"

class D2DTxEngine {
public:
  D2DTxEngine(const std::string & owner_name, int local_router_id, int remote_router_id,
              int num_classes, int num_vcs,
              int ucie_flit_payload, int ucie_pack_size, int ucie_pack_timeout,
              int ucie_class_buffer_capacity, int ucie_pack_delay,
              const std::vector<int> & class_priority,
              bool strict_scheduler_enabled);
  ~D2DTxEngine();

  void SetOwnerName(const std::string & owner_name);
  void AcceptLocalFlit(Flit * flit);
  void AdvancePackPipeline();
  void TrySchedulePack();

  bool HasSchedulerReadyUcieFlit() const;
  bool HasSchedulerReadyUcieFlit(const std::vector<int> & class_ready) const;
  UcieFlit * PopSchedulerReadyUcieFlit();
  UcieFlit * PopSchedulerReadyUcieFlit(const std::vector<int> & class_ready);

  bool HasPendingLocalCredit() const;
  Credit * PopPendingLocalCredit();

  int CurrentIngressOccupancy() const;
  int CurrentPackedUcieOccupancy() const;
  std::vector<int> CurrentClassBufferOccupancyByClass() const;
  std::vector<int> CurrentPackAccumulatorOccupancyByClass() const;
  long long PackTimeoutCount() const;

private:
  struct ClassBufferEntry {
    bool packed;
    std::deque<Flit *> flits;
    UcieFlit * ucie;
    std::vector<int> credit_vcs;
    int vc;
    int pid;
    int first_enqueue_time;
    int ready_time;
    bool closed;

    ClassBufferEntry()
      : packed(false),
        ucie(0),
        vc(-1),
        pid(-1),
        first_enqueue_time(-1),
        ready_time(-1),
        closed(false)
    {
    }
  };

  std::string _owner_name;
  int _local_router_id;
  int _remote_router_id;
  int _num_classes;
  int _num_vcs;
  int _ucie_flit_payload;
  int _ucie_pack_size;
  int _ucie_pack_timeout;
  int _ucie_class_buffer_capacity;
  int _ucie_pack_delay;
  std::vector<int> _class_priority;
  bool _strict_scheduler_enabled;
  int _rr_next_pack_class;
  int _rr_next_tx_class;

  std::vector<std::deque<ClassBufferEntry *> > _class_buffer;
  std::queue<Credit *> _local_credit_queue;
  long long _pack_timeout_count;

  void _FreeInternalState();
  int _ClassBufferOccupancy(int cl) const;
  bool _IsClassReady(int cl, const std::vector<int> & class_ready) const;
  bool _ClassHasReadyUcieFlit(int cl) const;
  int _SelectReadyTxClass(const std::vector<int> & class_ready) const;
  bool _TrySchedulePackForClass(int cl);
  void _QueueLocalCredit(int vc);
};
