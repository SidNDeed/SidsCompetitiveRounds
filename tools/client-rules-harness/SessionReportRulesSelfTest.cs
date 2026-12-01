using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>
    /// The harness's half of SessionReportRules (board row 30a). It lives
    /// HERE, under tools/, and not in plugin/SessionReportRules.cs, so the
    /// shipped DLL carries no fixture: the plugin build compiles only the
    /// rules half of this partial class, the harness compiles both.
    ///
    /// The five envelope fixtures are what GET /api/v1/report returned for
    /// backend/tests/test_session_report_pg.py's seeded world, one per kind -
    /// a ranked 1v1 series, a casual 1v1 session, a 2v2 series, a 1v2 series
    /// and a three-game FFA lobby sitting - captured with that module's
    /// SESSION_REPORT_ENVELOPE_DUMP hook; the run's random steam ids are
    /// replaced by fixed synthetic ones (Alpha ...0001 to Echo ...0005). A
    /// case names the field it reads and prints what the parser returned, so
    /// a failure says which part of the wire shape moved.
    /// </summary>
    internal static partial class SessionReportRules
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private const string A = "76561190000000001", B = "76561190000000002", C = "76561190000000003",
                             D = "76561190000000004", E = "76561190000000005";

        private const string RANKED_SERIES =
            @"{""v"":1,""kind"":""ranked"",""players"":[{""id"":""76561190000000002"",""name"":""Bravo"",""color"":""#99B3E6"",""team"":null},{""id"":""76561190000000001"",""name"":""Alpha"",""color"":""#E69988"",""team"":null}],""games"":[{""match_id"":""959f6112-728f-4613-9909-f76288e71e35"",""started_at"":""2026-09-01T12:00:00+00:00"",""duration_s"":124,""scores"":{""76561190000000001"":5,""76561190000000002"":3},""points"":{""76561190000000001"":12,""76561190000000002"":8},""timelines"":{""76561190000000001"":{""damage"":[[31.0,0],[62.0,150],[93.0,300],[124.0,420]],""shots"":[[41.3,10],[82.7,20],[124.0,30]],""hits"":[[41.3,4],[82.7,9],[124.0,15]],""blocks"":[[41.3,2],[82.7,4],[124.0,6]],""blocks_ok"":[[41.3,1],[82.7,3],[124.0,4]],""score"":[[6.0,1],[12.0,2],[18.0,3],[24.0,3],[30.0,2],[36.0,2],[42.0,3],[48.0,4],[54.0,5],[60.0,6],[66.0,6],[72.0,6],[78.0,7],[84.0,7],[90.0,6],[96.0,7],[102.0,8],[108.0,8],[114.0,9],[120.0,10]]},""76561190000000002"":{""damage"":[[31.0,0],[62.0,90],[93.0,200],[124.0,260]],""shots"":[[41.3,12],[82.7,24],[124.0,36]],""hits"":[[41.3,3],[82.7,8],[124.0,10]],""blocks"":[[41.3,1],[82.7,2],[124.0,3]],""blocks_ok"":[[41.3,0],[82.7,1],[124.0,1]],""score"":[[6.0,0],[12.0,0],[18.0,0],[24.0,1],[30.0,2],[36.0,3],[42.0,3],[48.0,2],[54.0,2],[60.0,2],[66.0,3],[72.0,4],[78.0,4],[84.0,5],[90.0,6],[96.0,6],[102.0,6],[108.0,7],[114.0,7],[120.0,6]]}},""available"":[""blocks"",""blocks_ok"",""damage"",""hits"",""score"",""shots""],""picks"":[{""t"":null,""id"":""76561190000000001"",""card"":""BombsAway""},{""t"":null,""id"":""76561190000000002"",""card"":""Leach""}],""deaths"":[{""t"":6.0,""id"":""76561190000000002""},{""t"":12.0,""id"":""76561190000000002""},{""t"":18.0,""id"":""76561190000000002""},{""t"":24.0,""id"":""76561190000000001""},{""t"":30.0,""id"":""76561190000000001""},{""t"":36.0,""id"":""76561190000000001""},{""t"":42.0,""id"":""76561190000000002""},{""t"":48.0,""id"":""76561190000000002""},{""t"":54.0,""id"":""76561190000000002""},{""t"":60.0,""id"":""76561190000000002""},{""t"":66.0,""id"":""76561190000000001""},{""t"":72.0,""id"":""76561190000000001""},{""t"":78.0,""id"":""76561190000000002""},{""t"":84.0,""id"":""76561190000000001""},{""t"":90.0,""id"":""76561190000000001""},{""t"":96.0,""id"":""76561190000000002""},{""t"":102.0,""id"":""76561190000000002""},{""t"":108.0,""id"":""76561190000000001""},{""t"":114.0,""id"":""76561190000000002""},{""t"":120.0,""id"":""76561190000000002""}],""end_build"":{""76561190000000001"":[""BombsAway""],""76561190000000002"":[""Leach""]},""end_stats"":{},""totals"":{""76561190000000001"":{""shots"":30,""hits"":15,""blocks"":6,""blocks_ok"":4,""damage"":420,""deaths"":6},""76561190000000002"":{""shots"":36,""hits"":10,""blocks"":3,""blocks_ok"":1,""damage"":260,""deaths"":10}},""gold"":{""76561190000000001"":2},""xp"":{""76561190000000001"":45,""76561190000000002"":33},""rules"":null},{""match_id"":""754b7aac-cb25-4773-8375-20bfd43b3a4a"",""started_at"":""2026-09-01T12:12:00+00:00"",""duration_s"":106,""scores"":{""76561190000000002"":5,""76561190000000001"":2},""points"":{""76561190000000002"":11,""76561190000000001"":6},""timelines"":{""76561190000000002"":{""damage"":[[26.5,0],[53.0,150],[79.5,300],[106.0,420]],""shots"":[[35.3,10],[70.7,20],[106.0,30]],""hits"":[[35.3,4],[70.7,9],[106.0,15]],""blocks"":[[35.3,2],[70.7,4],[106.0,6]],""blocks_ok"":[[35.3,1],[70.7,3],[106.0,4]],""score"":[[6.0,1],[12.0,2],[18.0,2],[24.0,3],[30.0,4],[36.0,4],[42.0,4],[48.0,5],[54.0,6],[60.0,6],[66.0,7],[72.0,8],[78.0,9],[84.0,9],[90.0,8],[96.0,9],[102.0,10]]},""76561190000000001"":{""damage"":[[26.5,0],[53.0,90],[79.5,200],[106.0,260]],""shots"":[[35.3,12],[70.7,24],[106.0,36]],""hits"":[[35.3,3],[70.7,8],[106.0,10]],""blocks"":[[35.3,1],[70.7,2],[106.0,3]],""blocks_ok"":[[35.3,0],[70.7,1],[106.0,1]],""score"":[[6.0,0],[12.0,0],[18.0,1],[24.0,1],[30.0,0],[36.0,1],[42.0,2],[48.0,2],[54.0,2],[60.0,3],[66.0,3],[72.0,2],[78.0,2],[84.0,3],[90.0,4],[96.0,4],[102.0,4]]}},""available"":[""blocks"",""blocks_ok"",""damage"",""hits"",""score"",""shots""],""picks"":[],""deaths"":[{""t"":6.0,""id"":""76561190000000001""},{""t"":12.0,""id"":""76561190000000001""},{""t"":18.0,""id"":""76561190000000002""},{""t"":24.0,""id"":""76561190000000001""},{""t"":30.0,""id"":""76561190000000001""},{""t"":36.0,""id"":""76561190000000002""},{""t"":42.0,""id"":""76561190000000002""},{""t"":48.0,""id"":""76561190000000001""},{""t"":54.0,""id"":""76561190000000001""},{""t"":60.0,""id"":""76561190000000002""},{""t"":66.0,""id"":""76561190000000001""},{""t"":72.0,""id"":""76561190000000001""},{""t"":78.0,""id"":""76561190000000001""},{""t"":84.0,""id"":""76561190000000002""},{""t"":90.0,""id"":""76561190000000002""},{""t"":96.0,""id"":""76561190000000001""},{""t"":102.0,""id"":""76561190000000001""}],""end_build"":{""76561190000000002"":[],""76561190000000001"":[]},""end_stats"":{},""totals"":{""76561190000000002"":{""shots"":30,""hits"":15,""blocks"":6,""blocks_ok"":4,""damage"":420,""deaths"":4},""76561190000000001"":{""shots"":36,""hits"":10,""blocks"":3,""blocks_ok"":1,""damage"":260,""deaths"":10}},""gold"":{""76561190000000002"":2},""xp"":{""76561190000000002"":45,""76561190000000001"":32},""rules"":null},{""match_id"":""cf92277b-2331-43a3-a8c4-f05374fd87a2"",""started_at"":""2026-09-01T12:24:00+00:00"",""duration_s"":130,""scores"":{""76561190000000001"":5,""76561190000000002"":4},""points"":{""76561190000000001"":11,""76561190000000002"":10},""timelines"":{""76561190000000001"":{""damage"":[[32.5,0],[65.0,150],[97.5,300],[130.0,420]],""shots"":[[43.3,10],[86.7,20],[130.0,30]],""hits"":[[43.3,4],[86.7,9],[130.0,15]],""blocks"":[[43.3,2],[86.7,4],[130.0,6]],""blocks_ok"":[[43.3,1],[86.7,3],[130.0,4]],""score"":[[6.0,0],[12.0,0],[18.0,0],[24.0,1],[30.0,2],[36.0,2],[42.0,2],[48.0,3],[54.0,4],[60.0,5],[66.0,5],[72.0,4],[78.0,5],[84.0,6],[90.0,6],[96.0,6],[102.0,6],[108.0,7],[114.0,8],[120.0,9],[126.0,10]]},""76561190000000002"":{""damage"":[[32.5,0],[65.0,90],[97.5,200],[130.0,260]],""shots"":[[43.3,12],[86.7,24],[130.0,36]],""hits"":[[43.3,3],[86.7,8],[130.0,10]],""blocks"":[[43.3,1],[86.7,2],[130.0,3]],""blocks_ok"":[[43.3,0],[86.7,1],[130.0,1]],""score"":[[6.0,1],[12.0,2],[18.0,3],[24.0,3],[30.0,2],[36.0,3],[42.0,4],[48.0,4],[54.0,4],[60.0,4],[66.0,5],[72.0,6],[78.0,6],[84.0,6],[90.0,7],[96.0,8],[102.0,9],[108.0,9],[114.0,8],[120.0,8],[126.0,8]]}},""available"":[""blocks"",""blocks_ok"",""damage"",""hits"",""score"",""shots""],""picks"":[],""deaths"":[{""t"":6.0,""id"":""76561190000000001""},{""t"":12.0,""id"":""76561190000000001""},{""t"":18.0,""id"":""76561190000000001""},{""t"":24.0,""id"":""76561190000000002""},{""t"":30.0,""id"":""76561190000000002""},{""t"":36.0,""id"":""76561190000000001""},{""t"":42.0,""id"":""76561190000000001""},{""t"":48.0,""id"":""76561190000000002""},{""t"":54.0,""id"":""76561190000000002""},{""t"":60.0,""id"":""76561190000000002""},{""t"":66.0,""id"":""76561190000000001""},{""t"":72.0,""id"":""76561190000000001""},{""t"":78.0,""id"":""76561190000000002""},{""t"":84.0,""id"":""76561190000000002""},{""t"":90.0,""id"":""76561190000000001""},{""t"":96.0,""id"":""76561190000000001""},{""t"":102.0,""id"":""76561190000000001""},{""t"":108.0,""id"":""76561190000000002""},{""t"":114.0,""id"":""76561190000000002""},{""t"":120.0,""id"":""76561190000000002""},{""t"":126.0,""id"":""76561190000000002""}],""end_build"":{""76561190000000001"":[],""76561190000000002"":[]},""end_stats"":{},""totals"":{""76561190000000001"":{""shots"":30,""hits"":15,""blocks"":6,""blocks_ok"":4,""damage"":420,""deaths"":8},""76561190000000002"":{""shots"":36,""hits"":10,""blocks"":3,""blocks_ok"":1,""damage"":260,""deaths"":10}},""gold"":{""76561190000000001"":2},""xp"":{""76561190000000001"":45,""76561190000000002"":34},""rules"":null}],""set_summary"":{""rating"":{""76561190000000002"":{""before"":1500.0,""after"":1488.5,""delta"":-11.5},""76561190000000001"":{""before"":1600.0,""after"":1611.5,""delta"":11.5}},""gold"":{""76561190000000001"":25,""76561190000000002"":5},""gold_total"":{""76561190000000001"":29,""76561190000000002"":7},""xp_total"":{""76561190000000001"":122,""76561190000000002"":112}},""truncated"":false,""games_omitted"":0}";

        private const string CASUAL_SESSION =
            @"{""v"":1,""kind"":""casual"",""players"":[{""id"":""76561190000000002"",""name"":""Bravo"",""color"":""#99B3E6"",""team"":null},{""id"":""76561190000000001"",""name"":""Alpha"",""color"":""#E69988"",""team"":null}],""games"":[{""match_id"":""669b52e2-dcaa-4b1d-8bee-1b4b065117e6"",""started_at"":""2026-09-01T12:40:00+00:00"",""duration_s"":64,""scores"":{""76561190000000001"":5,""76561190000000002"":0},""points"":{""76561190000000001"":10,""76561190000000002"":0},""timelines"":{""76561190000000001"":{""damage"":[[16.0,0],[32.0,150],[48.0,300],[64.0,420]],""shots"":[[21.3,10],[42.7,20],[64.0,30]],""hits"":[[21.3,4],[42.7,9],[64.0,15]],""blocks"":[[21.3,2],[42.7,4],[64.0,6]],""blocks_ok"":[[21.3,1],[42.7,3],[64.0,4]],""score"":[[6.0,1],[12.0,2],[18.0,3],[24.0,4],[30.0,5],[36.0,6],[42.0,7],[48.0,8],[54.0,9],[60.0,10]]},""76561190000000002"":{""damage"":[[16.0,0],[32.0,90],[48.0,200],[64.0,260]],""shots"":[[21.3,12],[42.7,24],[64.0,36]],""hits"":[[21.3,3],[42.7,8],[64.0,10]],""blocks"":[[21.3,1],[42.7,2],[64.0,3]],""blocks_ok"":[[21.3,0],[42.7,1],[64.0,1]],""score"":[[6.0,0],[12.0,0],[18.0,0],[24.0,0],[30.0,0],[36.0,0],[42.0,0],[48.0,0],[54.0,0],[60.0,0]]}},""available"":[""blocks"",""blocks_ok"",""damage"",""hits"",""score"",""shots""],""picks"":[],""deaths"":[{""t"":6.0,""id"":""76561190000000002""},{""t"":12.0,""id"":""76561190000000002""},{""t"":18.0,""id"":""76561190000000002""},{""t"":24.0,""id"":""76561190000000002""},{""t"":30.0,""id"":""76561190000000002""},{""t"":36.0,""id"":""76561190000000002""},{""t"":42.0,""id"":""76561190000000002""},{""t"":48.0,""id"":""76561190000000002""},{""t"":54.0,""id"":""76561190000000002""},{""t"":60.0,""id"":""76561190000000002""}],""end_build"":{""76561190000000001"":[],""76561190000000002"":[]},""end_stats"":{},""totals"":{""76561190000000001"":{""shots"":30,""hits"":15,""blocks"":6,""blocks_ok"":4,""damage"":420,""deaths"":0},""76561190000000002"":{""shots"":36,""hits"":10,""blocks"":3,""blocks_ok"":1,""damage"":260,""deaths"":10}},""gold"":{""76561190000000001"":2},""xp"":{""76561190000000001"":45,""76561190000000002"":30},""rules"":null},{""match_id"":""863243fd-e581-4745-a180-c39dc16d23f1"",""started_at"":""2026-09-01T12:50:00+00:00"",""duration_s"":100,""scores"":{""76561190000000002"":5,""76561190000000001"":3},""points"":{""76561190000000002"":10,""76561190000000001"":6},""timelines"":{""76561190000000002"":{""damage"":[[25.0,0],[50.0,150],[75.0,300],[100.0,420]],""shots"":[[33.3,10],[66.7,20],[100.0,30]],""hits"":[[33.3,4],[66.7,9],[100.0,15]],""blocks"":[[33.3,2],[66.7,4],[100.0,6]],""blocks_ok"":[[33.3,1],[66.7,3],[100.0,4]],""score"":[[6.0,0],[12.0,0],[18.0,0],[24.0,0],[30.0,0],[36.0,0],[42.0,1],[48.0,2],[54.0,3],[60.0,4],[66.0,5],[72.0,6],[78.0,7],[84.0,8],[90.0,9],[96.0,10]]},""76561190000000001"":{""damage"":[[25.0,0],[50.0,90],[75.0,200],[100.0,260]],""shots"":[[33.3,12],[66.7,24],[100.0,36]],""hits"":[[33.3,3],[66.7,8],[100.0,10]],""blocks"":[[33.3,1],[66.7,2],[100.0,3]],""blocks_ok"":[[33.3,0],[66.7,1],[100.0,1]],""score"":[[6.0,1],[12.0,2],[18.0,3],[24.0,4],[30.0,5],[36.0,6],[42.0,6],[48.0,6],[54.0,6],[60.0,6],[66.0,6],[72.0,6],[78.0,6],[84.0,6],[90.0,6],[96.0,6]]}},""available"":[""blocks"",""blocks_ok"",""damage"",""hits"",""score"",""shots""],""picks"":[],""deaths"":[{""t"":6.0,""id"":""76561190000000002""},{""t"":12.0,""id"":""76561190000000002""},{""t"":18.0,""id"":""76561190000000002""},{""t"":24.0,""id"":""76561190000000002""},{""t"":30.0,""id"":""76561190000000002""},{""t"":36.0,""id"":""76561190000000002""},{""t"":42.0,""id"":""76561190000000001""},{""t"":48.0,""id"":""76561190000000001""},{""t"":54.0,""id"":""76561190000000001""},{""t"":60.0,""id"":""76561190000000001""},{""t"":66.0,""id"":""76561190000000001""},{""t"":72.0,""id"":""76561190000000001""},{""t"":78.0,""id"":""76561190000000001""},{""t"":84.0,""id"":""76561190000000001""},{""t"":90.0,""id"":""76561190000000001""},{""t"":96.0,""id"":""76561190000000001""}],""end_build"":{""76561190000000002"":[],""76561190000000001"":[]},""end_stats"":{},""totals"":{""76561190000000002"":{""shots"":30,""hits"":15,""blocks"":6,""blocks_ok"":4,""damage"":420,""deaths"":6},""76561190000000001"":{""shots"":36,""hits"":10,""blocks"":3,""blocks_ok"":1,""damage"":260,""deaths"":10}},""gold"":{""76561190000000002"":2},""xp"":{""76561190000000002"":45,""76561190000000001"":33},""rules"":null}],""set_summary"":{""rating"":{},""gold"":{""76561190000000001"":2,""76561190000000002"":2},""gold_total"":{""76561190000000001"":2,""76561190000000002"":2},""xp_total"":{""76561190000000001"":78,""76561190000000002"":75}},""truncated"":true,""games_omitted"":1}";

        private const string TEAM_SERIES =
            @"{""v"":1,""kind"":""team"",""players"":[{""id"":""76561190000000001"",""name"":""Alpha"",""color"":""#99B3E6"",""team"":1},{""id"":""76561190000000003"",""name"":""Charlie"",""color"":""#E69988"",""team"":1},{""id"":""76561190000000002"",""name"":""Bravo"",""color"":""#8FD18F"",""team"":2},{""id"":""76561190000000004"",""name"":""Delta"",""color"":""#E6C866"",""team"":2}],""games"":[{""match_id"":""6f31da27-d85d-42de-a3b2-457439843236"",""started_at"":""2026-09-01T13:06:00+00:00"",""duration_s"":300,""scores"":{""76561190000000001"":5,""76561190000000003"":5,""76561190000000002"":3,""76561190000000004"":3},""points"":{""76561190000000001"":10,""76561190000000003"":10,""76561190000000002"":6,""76561190000000004"":6},""timelines"":{""76561190000000001"":{""damage"":[[150.0,0],[300.0,300]],""shots"":[[150.0,5],[300.0,10]],""hits"":[[150.0,2],[300.0,6]],""fps"":[[150.0,60],[300.0,61]]},""76561190000000003"":{},""76561190000000002"":{},""76561190000000004"":{}},""available"":[""damage"",""fps"",""hits"",""shots""],""picks"":[],""deaths"":[],""end_build"":{""76561190000000001"":[],""76561190000000003"":[],""76561190000000002"":[],""76561190000000004"":[]},""end_stats"":{},""totals"":{""76561190000000001"":{""shots"":10,""hits"":6,""keys"":80,""active_s"":200.0}},""gold"":{""76561190000000001"":1},""xp"":{},""rules"":null},{""match_id"":""2002dfbe-4abd-4568-81d2-a0eca675816f"",""started_at"":""2026-09-01T13:13:00+00:00"",""duration_s"":300,""scores"":{""76561190000000001"":5,""76561190000000003"":5,""76561190000000002"":2,""76561190000000004"":2},""points"":{""76561190000000001"":10,""76561190000000003"":10,""76561190000000002"":4,""76561190000000004"":4},""timelines"":{""76561190000000001"":{""damage"":[[150.0,0],[300.0,300]],""shots"":[[150.0,5],[300.0,10]],""hits"":[[150.0,2],[300.0,6]],""fps"":[[150.0,60],[300.0,61]]},""76561190000000003"":{},""76561190000000002"":{},""76561190000000004"":{}},""available"":[""damage"",""fps"",""hits"",""shots""],""picks"":[],""deaths"":[],""end_build"":{""76561190000000001"":[],""76561190000000003"":[],""76561190000000002"":[],""76561190000000004"":[]},""end_stats"":{},""totals"":{""76561190000000001"":{""shots"":10,""hits"":6,""keys"":80,""active_s"":200.0}},""gold"":{""76561190000000001"":1},""xp"":{},""rules"":null}],""set_summary"":{""rating"":{""76561190000000001"":{""before"":null,""after"":null,""delta"":9.0},""76561190000000003"":{""before"":null,""after"":null,""delta"":9.0},""76561190000000002"":{""before"":null,""after"":null,""delta"":-9.0},""76561190000000004"":{""before"":null,""after"":null,""delta"":-9.0}},""gold"":{},""gold_total"":{""76561190000000001"":0,""76561190000000003"":0,""76561190000000002"":0,""76561190000000004"":0},""xp_total"":{""76561190000000001"":120,""76561190000000003"":110,""76561190000000002"":90,""76561190000000004"":95}},""truncated"":false,""games_omitted"":0}";

        private const string OVT_SERIES =
            @"{""v"":1,""kind"":""ovt"",""players"":[{""id"":""76561190000000001"",""name"":""Alpha"",""color"":""#99B3E6"",""team"":1},{""id"":""76561190000000002"",""name"":""Bravo"",""color"":""#E69988"",""team"":2},{""id"":""76561190000000003"",""name"":""Charlie"",""color"":""#8FD18F"",""team"":2}],""games"":[{""match_id"":""52bdc6e8-f2d9-4a0f-88df-039bd43ece37"",""started_at"":""2026-09-01T13:22:00+00:00"",""duration_s"":240,""scores"":{""76561190000000001"":5,""76561190000000002"":4,""76561190000000003"":4},""points"":{""76561190000000001"":10,""76561190000000002"":8,""76561190000000003"":8},""timelines"":{""76561190000000001"":{""damage"":[[80.0,0],[160.0,200],[240.0,380]]},""76561190000000002"":{},""76561190000000003"":{}},""available"":[""damage""],""picks"":[],""deaths"":[],""end_build"":{""76561190000000001"":[],""76561190000000002"":[],""76561190000000003"":[]},""end_stats"":{},""totals"":{},""gold"":{},""xp"":{},""rules"":null},{""match_id"":""a7b898c2-4f74-41be-8e63-e64b6c2229d1"",""started_at"":""2026-09-01T13:28:00+00:00"",""duration_s"":240,""scores"":{""76561190000000001"":3,""76561190000000002"":5,""76561190000000003"":5},""points"":{""76561190000000001"":6,""76561190000000002"":10,""76561190000000003"":10},""timelines"":{""76561190000000001"":{""damage"":[[80.0,0],[160.0,200],[240.0,380]]},""76561190000000002"":{},""76561190000000003"":{}},""available"":[""damage""],""picks"":[],""deaths"":[],""end_build"":{""76561190000000001"":[],""76561190000000002"":[],""76561190000000003"":[]},""end_stats"":{},""totals"":{},""gold"":{},""xp"":{},""rules"":null}],""set_summary"":{""rating"":{""76561190000000001"":{""before"":null,""after"":null,""delta"":6.0},""76561190000000002"":{""before"":null,""after"":null,""delta"":-3.0},""76561190000000003"":{""before"":null,""after"":null,""delta"":-3.0}},""gold"":{""76561190000000001"":3,""76561190000000002"":1,""76561190000000003"":1},""gold_total"":{""76561190000000001"":3,""76561190000000002"":1,""76561190000000003"":1},""xp_total"":{""76561190000000001"":70,""76561190000000002"":50,""76561190000000003"":55}},""truncated"":false,""games_omitted"":0}";

        private const string FFA_LOBBY =
            @"{""v"":1,""kind"":""ffa"",""players"":[{""id"":""76561190000000001"",""name"":""Alpha"",""color"":""#99B3E6"",""team"":null},{""id"":""76561190000000002"",""name"":""Bravo"",""color"":""#E69988"",""team"":null},{""id"":""76561190000000004"",""name"":""Delta"",""color"":""#8FD18F"",""team"":null},{""id"":""76561190000000005"",""name"":""Echo"",""color"":""#E6C866"",""team"":null},{""id"":""76561190000000003"",""name"":""Charlie"",""color"":""#C48CFF"",""team"":null}],""games"":[{""match_id"":""cd5c1c6f-ecc4-4d7b-9470-b69744b4aee4"",""started_at"":""2026-09-01T13:40:00+00:00"",""duration_s"":200,""scores"":{""76561190000000001"":3,""76561190000000002"":1,""76561190000000003"":0},""points"":{""76561190000000001"":6,""76561190000000002"":2,""76561190000000003"":0},""timelines"":{""76561190000000001"":{""kills"":[[100.0,0],[200.0,3]],""score"":[[22.2,0.5],[44.4,1.0],[66.7,1.0],[88.9,1.0],[111.1,1.5],[133.3,1.5],[155.6,2.0],[177.8,2.5],[200.0,3.0]]},""76561190000000002"":{""kills"":[[100.0,0],[200.0,1]],""score"":[[22.2,0.0],[44.4,0.0],[66.7,0.5],[88.9,1.0],[111.1,1.0],[133.3,1.0],[155.6,1.0],[177.8,1.0],[200.0,1.0]]},""76561190000000003"":{""kills"":[[100.0,0],[200.0,0]],""score"":[[22.2,0.0],[44.4,0.0],[66.7,0.0],[88.9,0.0],[111.1,0.0],[133.3,0.5],[155.6,0.0],[177.8,0.0],[200.0,0.0]]}},""available"":[""kills"",""score""],""picks"":[{""t"":null,""id"":""76561190000000001"",""card"":""CardA0""},{""t"":null,""id"":""76561190000000003"",""card"":""CardC2""},{""t"":null,""id"":""76561190000000002"",""card"":""CardB1""}],""deaths"":[],""end_build"":{""76561190000000001"":[""CardA0""],""76561190000000002"":[""CardB1""],""76561190000000003"":[""CardC2""]},""end_stats"":{},""totals"":{""76561190000000001"":{""damage"":400,""kills"":3},""76561190000000002"":{""damage"":200,""kills"":1},""76561190000000003"":{""damage"":100,""kills"":0}},""gold"":{""76561190000000001"":3,""76561190000000002"":1,""76561190000000003"":1},""xp"":{""76561190000000001"":23,""76561190000000002"":21,""76561190000000003"":20},""settings"":{""score_target"":3,""card_cap"":5,""initial_picks"":1,""card_candidates"":5,""same_card_rule"":false,""sudden_death"":false}},{""match_id"":""9cc79400-d0d6-4e5b-9238-61d133ef30d0"",""started_at"":""2026-09-01T13:50:00+00:00"",""duration_s"":200,""scores"":{""76561190000000002"":3,""76561190000000001"":1,""76561190000000004"":0},""points"":{""76561190000000002"":6,""76561190000000001"":2,""76561190000000004"":0},""timelines"":{""76561190000000002"":{""kills"":[[100.0,0],[200.0,3]],""score"":[[22.2,0.5],[44.4,1.0],[66.7,1.0],[88.9,1.0],[111.1,1.5],[133.3,2.0],[155.6,2.0],[177.8,2.5],[200.0,3.0]]},""76561190000000001"":{""kills"":[[100.0,0],[200.0,1]],""score"":[[22.2,0.0],[44.4,0.0],[66.7,0.5],[88.9,1.0],[111.1,1.0],[133.3,1.0],[155.6,1.0],[177.8,1.0],[200.0,1.0]]},""76561190000000004"":{""kills"":[[100.0,0],[200.0,0]],""score"":[[22.2,0.0],[44.4,0.0],[66.7,0.0],[88.9,0.0],[111.1,0.0],[133.3,0.0],[155.6,0.5],[177.8,0.5],[200.0,0.0]]}},""available"":[""kills"",""score""],""picks"":[{""t"":null,""id"":""76561190000000004"",""card"":""CardD3""},{""t"":null,""id"":""76561190000000002"",""card"":""CardB1""},{""t"":null,""id"":""76561190000000001"",""card"":""CardA0""}],""deaths"":[],""end_build"":{""76561190000000002"":[""CardB1""],""76561190000000001"":[""CardA0""],""76561190000000004"":[""CardD3""]},""end_stats"":{},""totals"":{""76561190000000002"":{""damage"":400,""kills"":3},""76561190000000001"":{""damage"":200,""kills"":1},""76561190000000004"":{""damage"":100,""kills"":0}},""gold"":{""76561190000000002"":3,""76561190000000001"":1,""76561190000000004"":1},""xp"":{""76561190000000002"":23,""76561190000000001"":21,""76561190000000004"":20},""settings"":{""score_target"":3,""card_cap"":5,""initial_picks"":1,""card_candidates"":5,""same_card_rule"":false,""sudden_death"":false}},{""match_id"":""7cea2fe8-9ffe-4725-bcc4-e3c6cdfc88b0"",""started_at"":""2026-09-01T14:00:00+00:00"",""duration_s"":200,""scores"":{""76561190000000001"":3,""76561190000000002"":1,""76561190000000004"":0,""76561190000000005"":0},""points"":{""76561190000000001"":6,""76561190000000002"":2,""76561190000000004"":0,""76561190000000005"":0},""timelines"":{""76561190000000001"":{""kills"":[[100.0,0],[200.0,3]],""score"":[[18.2,0.0],[36.4,0.5],[54.5,1.0],[72.7,1.0],[90.9,1.0],[109.1,1.0],[127.3,1.5],[145.5,2.0],[163.6,2.5],[181.8,2.5],[200.0,3.0]]},""76561190000000002"":{""kills"":[[100.0,0],[200.0,1]],""score"":[[18.2,0.0],[36.4,0.0],[54.5,0.0],[72.7,0.5],[90.9,0.5],[109.1,1.0],[127.3,1.0],[145.5,1.0],[163.6,1.0],[181.8,1.5],[200.0,1.0]]},""76561190000000004"":{""kills"":[[100.0,0],[200.0,0]],""score"":[[18.2,0.0],[36.4,0.0],[54.5,0.0],[72.7,0.0],[90.9,0.0],[109.1,0.0],[127.3,0.0],[145.5,0.0],[163.6,0.0],[181.8,0.0],[200.0,0.0]]},""76561190000000005"":{""kills"":[[100.0,0],[200.0,0]],""score"":[[18.2,0.5],[36.4,0.5],[54.5,0.0],[72.7,0.0],[90.9,0.5],[109.1,0.0],[127.3,0.0],[145.5,0.0],[163.6,0.0],[181.8,0.0],[200.0,0.0]]}},""available"":[""kills"",""score""],""picks"":[{""t"":null,""id"":""76561190000000004"",""card"":""CardD3""},{""t"":null,""id"":""76561190000000002"",""card"":""CardB1""},{""t"":null,""id"":""76561190000000001"",""card"":""CardA0""},{""t"":null,""id"":""76561190000000005"",""card"":""CardE4""}],""deaths"":[],""end_build"":{""76561190000000001"":[""CardA0""],""76561190000000002"":[""CardB1""],""76561190000000004"":[""CardD3""],""76561190000000005"":[""CardE4""]},""end_stats"":{},""totals"":{""76561190000000001"":{""damage"":400,""kills"":3},""76561190000000002"":{""damage"":200,""kills"":1},""76561190000000004"":{""damage"":100,""kills"":0},""76561190000000005"":{""damage"":100,""kills"":0}},""gold"":{""76561190000000001"":3,""76561190000000002"":1,""76561190000000004"":1,""76561190000000005"":1},""xp"":{""76561190000000001"":23,""76561190000000002"":21,""76561190000000004"":20,""76561190000000005"":20},""settings"":{""score_target"":3,""card_cap"":5,""initial_picks"":1,""card_candidates"":5,""same_card_rule"":false,""sudden_death"":false}}],""set_summary"":{""rating"":{""76561190000000001"":{""before"":1500.0,""after"":1519.5,""delta"":19.5},""76561190000000002"":{""before"":1500.0,""after"":1503.0,""delta"":3.0},""76561190000000003"":{""before"":1500.0,""after"":1490.0,""delta"":-10.0},""76561190000000004"":{""before"":1500.0,""after"":1486.0,""delta"":-14.0},""76561190000000005"":{""before"":1500.0,""after"":1492.0,""delta"":-8.0}},""gold"":{""76561190000000001"":7,""76561190000000002"":5,""76561190000000003"":1,""76561190000000004"":2,""76561190000000005"":1},""gold_total"":{""76561190000000001"":7,""76561190000000002"":5,""76561190000000003"":1,""76561190000000004"":2,""76561190000000005"":1},""xp_total"":{""76561190000000001"":67,""76561190000000002"":65,""76561190000000003"":20,""76561190000000004"":40,""76561190000000005"":20}},""truncated"":false,""games_omitted"":0}";

        // A display name and a card name carrying every character a string-blind
        // slicer would take for structure.
        private const string HOSTILE =
            @"{""v"":1,""kind"":""casual"",""players"":[{""id"":""1"",""name"":""Br\""}],{[ace"",""color"":""#fff""},{""id"":""2"",""name"":""x""}],""games"":[{""match_id"":""m1"",""scores"":{""1"":2,""2"":1},""picks"":[{""id"":""1"",""card"":""x]}\""{""},{""id"":""2"",""card"":""""}]}]}";

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            RankedCases(r);
            CasualCases(r);
            TeamCases(r);
            OvtCases(r);
            FfaCases(r);
            PresenceCases(r);
            ProvenanceCases(r);
            RobustnessCases(r);
            OverlayCases(r);
            LayoutCases(r);
            DeriveCases(r);
            RaceCases(r);
            BroadcastCases(r);
            SidesCases(r);
            ColourCases(r);
            PlayStatsCases(r);      // SESSION-STATS-1 (SessionReportPlayStatsSelfTest.cs)
            return r;
        }

        private static void RankedCases(SelfTestResult r)
        {
            var e = Parse(RANKED_SERIES);
            if (e == null) { Check(r, "ranked: the envelope parses", false, "null"); return; }
            Check(r, "ranked: kind, version and roster order", e.V == 1 && e.Kind == "ranked" && Ids(e) == B + "," + A,
                  e.V + " " + e.Kind + " " + Ids(e));
            bool three = e.Games.Count == 3;
            Check(r, "ranked: three games in order with their scores", three
                  && Sc(e.Games[0], A) == 5 && Sc(e.Games[0], B) == 3 && Sc(e.Games[1], B) == 5 && Sc(e.Games[1], A) == 2
                  && Sc(e.Games[2], A) == 5 && Sc(e.Games[2], B) == 4, Scores(e));
            var g0 = three ? e.Games[0] : new Game();
            Check(r, "ranked: game 1 picks in pick order with their pickers", g0.Picks.Count == 2
                  && g0.Picks[0].Id == A && g0.Picks[0].Card == "BombsAway" && g0.Picks[1].Id == B && g0.Picks[1].Card == "Leach",
                  PickText(g0));
            List<Pt> score = Stream(g0, A, "score");
            Check(r, "ranked: the score timeline keeps every sample", score != null && score.Count == 20 && score[0].X >= 0f,
                  score == null ? "no stream" : score.Count + " samples, first t=" + score[0].X.ToString(INV));
            bool deathsOk = g0.Deaths.Count > 0;
            foreach (var d in g0.Deaths) deathsOk &= d.T >= 0f && (d.Id == A || d.Id == B);
            Check(r, "ranked: deaths carry a time and a roster id", deathsOk, g0.Deaths.Count + " deaths");
            Check(r, "ranked: set rating before, after and delta", Rt(e, A, 1600f, 1611.5f, 11.5f) && Rt(e, B, 1500f, 1488.5f, -11.5f),
                  RatingText(e, A) + " / " + RatingText(e, B));
            Check(r, "ranked: set gold per player", Gold(e, A) == 25 && Gold(e, B) == 5 && e.Gold.Count == 2,
                  Gold(e, A) + "/" + Gold(e, B));
            Check(r, "ranked: the available streams are the recorded ones", g0.Available.Contains("score")
                  && g0.Available.Contains("damage") && !g0.Available.Contains("ping"), string.Join(",", Sorted(g0.Available)));
        }

        private static void CasualCases(SelfTestResult r)
        {
            var e = Parse(CASUAL_SESSION);
            if (e == null) { Check(r, "casual: the envelope parses", false, "null"); return; }
            Check(r, "casual: a truncated set counts the game it left out", e.Kind == "casual" && e.Truncated
                  && e.GamesOmitted == 1 && e.Games.Count == 2, e.Kind + " truncated=" + e.Truncated + " omitted="
                  + e.GamesOmitted + " games=" + e.Games.Count);
            Dictionary<string, float> tb = null;
            if (e.Games.Count > 0) e.Games[0].Totals.TryGetValue(B, out tb);
            Check(r, "casual: totals are sparse - an unrecorded counter has no key, never a zero",
                  tb != null && tb.ContainsKey("deaths") && tb["deaths"] == 10f && !tb.ContainsKey("kills"),
                  tb == null ? "no totals" : string.Join(",", Sorted(tb.Keys)));
            Check(r, "casual: no rating, the set gold per player", e.Rating.Count == 0 && Gold(e, A) == 2 && Gold(e, B) == 2,
                  "rating=" + e.Rating.Count + " gold=" + Gold(e, A) + "/" + Gold(e, B));
        }

        private static void TeamCases(SelfTestResult r)
        {
            var e = Parse(TEAM_SERIES);
            if (e == null) { Check(r, "team: the envelope parses", false, "null"); return; }
            Check(r, "team: kind and two sides of two", e.Kind == "team" && Ids(e) == A + "," + C + "," + B + "," + D
                  && Teams(e) == "1,1,2,2", e.Kind + " " + Ids(e) + " teams " + Teams(e));
            var g0 = e.Games.Count == 2 ? e.Games[0] : new Game();
            Check(r, "team: every seat carries its side's rounds", Sc(g0, A) == 5 && Sc(g0, C) == 5 && Sc(g0, B) == 3 && Sc(g0, D) == 3,
                  Scores(e));
            Dictionary<string, List<Pt>> cs;
            bool empty = g0.Timelines.TryGetValue(C, out cs) && cs != null && cs.Count == 0;
            Check(r, "team: a seat with no telemetry has an empty stream map", empty && Stream(g0, A, "damage") != null,
                  empty ? "C empty, A damage " + (Stream(g0, A, "damage") != null) : "C missing or non-empty");
            RatingEntry rc;
            bool deltaOnly = e.Rating.TryGetValue(C, out rc) && rc != null && !rc.Before.HasValue && !rc.After.HasValue
                             && Math.Abs(rc.Delta - 9f) < 1e-3f;
            Check(r, "team: a rating delta without before and after", deltaOnly, RatingText(e, C));
            Check(r, "team: no set gold is an empty map", e.Gold.Count == 0, "gold entries " + e.Gold.Count);
        }

        private static void OvtCases(SelfTestResult r)
        {
            var e = Parse(OVT_SERIES);
            if (e == null) { Check(r, "1v2: the envelope parses", false, "null"); return; }
            Check(r, "1v2: the solo is side 1 and the duo side 2", e.Kind == "ovt" && Ids(e) == A + "," + B + "," + C
                  && Teams(e) == "1,2,2", e.Kind + " " + Ids(e) + " teams " + Teams(e));
            var g1 = e.Games.Count == 2 ? e.Games[1] : new Game();
            Check(r, "1v2: game 2 scores and its one recorded stream", Sc(g1, A) == 3 && Sc(g1, B) == 5 && Sc(g1, C) == 5
                  && g1.Available.Count == 1 && g1.Available.Contains("damage"), Scores(e) + " available "
                  + string.Join(",", Sorted(g1.Available)));
            Check(r, "1v2: rating deltas per seat", Rt(e, A, null, null, 6f) && Rt(e, B, null, null, -3f),
                  RatingText(e, A) + " / " + RatingText(e, B));
        }

        private static void FfaCases(SelfTestResult r)
        {
            var e = Parse(FFA_LOBBY);
            if (e == null) { Check(r, "ffa: the envelope parses", false, "null"); return; }
            Check(r, "ffa: kind, three games and the union roster in order", e.Kind == "ffa" && e.Games.Count == 3
                  && Ids(e) == A + "," + B + "," + D + "," + E + "," + C, e.Kind + " games=" + e.Games.Count + " " + Ids(e));
            if (e.Games.Count != 3) return;
            Game g0 = e.Games[0], g1 = e.Games[1], g2 = e.Games[2];
            Check(r, "ffa: a player who sat a game out has no score key in it", g0.Scores.Count == 3 && g0.Scores.ContainsKey(C)
                  && !g0.Scores.ContainsKey(D) && g1.Scores.ContainsKey(D) && !g1.Scores.ContainsKey(C),
                  "g1 " + string.Join(",", Sorted(g0.Scores.Keys)) + " g2 " + string.Join(",", Sorted(g1.Scores.Keys)));
            List<string> ab;
            bool built = g2.EndBuild.TryGetValue(A, out ab) && ab != null && ab.Count == 1 && ab[0] == "CardA0";
            bool picked = g2.Picks.Count == 4 && g2.Picks.Exists(p => p.Id == E && p.Card == "CardE4");
            Check(r, "ffa: game 3 picks and end builds", built && picked, PickText(g2));
            Check(r, "ffa: the set rating and gold over the sitting", Rt(e, C, 1500f, 1490f, -10f) && Gold(e, A) == 7,
                  RatingText(e, C) + " gold A " + Gold(e, A));
            List<Pt> kills = Stream(g0, A, "kills");
            Check(r, "ffa: the kills stream parses", kills != null && kills.Count == 2,
                  kills == null ? "no stream" : kills.Count + " samples");
        }

        // Round 2 M1: a game names only the players who PLAYED it. The FFA
        // lobby is fluid: Charlie plays game 1 only, Delta joins in game 2 and
        // Echo in game 3, so the union roster names two players game 1 lacks.
        private static void PresenceCases(SelfTestResult r)
        {
            var e = Parse(FFA_LOBBY);
            if (e == null || e.Games.Count != 3) { Check(r, "presence: the FFA lobby parses", false, "null"); return; }
            Game g0 = e.Games[0], g1 = e.Games[1], g2 = e.Games[2];
            string s0 = StandText(e, g0), s1 = StandText(e, g1), s2 = StandText(e, g2);
            Check(r, "presence: a fluid lobby's game lists only who played it, best first (Delta joins in game 2)",
                  s0 == "Alpha 3,Bravo 1,Charlie 0" && s1 == "Bravo 3,Alpha 1,Delta 0" && s2 == "Alpha 3,Bravo 1,Delta 0,Echo 0",
                  "game 1 [" + s0 + "] game 2 [" + s1 + "] game 3 [" + s2 + "]");
            Check(r, "presence (control): the union roster names two players game 1 does not have",
                  e.Players.Count == 5 && !g0.Scores.ContainsKey(D) && !g0.Scores.ContainsKey(E) && g0.Scores.ContainsKey(C),
                  "roster " + e.Players.Count + ", game 1 keys " + g0.Scores.Count);

            var t = Parse(TEAM_SERIES);
            if (t == null || t.Games.Count == 0) { Check(r, "presence: the 2v2 series parses", false, "null"); return; }
            int at1, at2, h1, h2;
            int s1s = SideScore(t.Games[0], t.Players, 1, out at1), s2s = SideScore(t.Games[0], t.Players, 2, out at2);
            var half = new Game();
            half.Scores[A] = 5;
            int hs1 = SideScore(half, t.Players, 1, out h1), hs2 = SideScore(half, t.Players, 2, out h2);
            Check(r, "presence: a side's score is its first playing seat's key; a side with no key has none",
                  s1s == 5 && s2s == 3 && at1 == 0 && at2 == 2 && hs1 == 5 && h1 == 0 && hs2 == -1 && h2 == -1,
                  "sides " + s1s + "@" + at1 + " " + s2s + "@" + at2 + "; one side keyed: " + hs1 + "@" + h1 + " " + hs2 + "@" + h2);

            var p = Parse(RANKED_SERIES);
            var lone = new Game();
            lone.Scores[A] = 5;
            int a, b, ia, ib;
            var ps = p == null ? new List<Side>() : Sides(p.Kind, p.Players);
            bool full = p != null && p.Games.Count > 0 && SideScores(p.Kind, p.Games[0], p.Players, ps, out a, out b, out ia, out ib)
                        && ia == 0 && ib == 1 && a + b > 0;
            bool one = p != null && SideScores(p.Kind, lone, p.Players, ps, out a, out b, out ia, out ib);
            Check(r, "presence: a two-sided score line needs a key on each side", full && !one,
                  "both keyed -> " + full + ", one keyed -> " + one);
        }

        private static string StandText(Envelope e, Game g)
        {
            var l = new List<string>();
            foreach (int i in Standings(g, e.Players)) l.Add(e.Players[i].Name + " " + g.Scores[e.Players[i].Id].ToString(INV));
            return string.Join(",", l.ToArray());
        }

        // Round 2 L1: the metrics one parsed game records, in the report's
        // metric names (harness-only: the plugin never needs this list).
        private static HashSet<string> RecordedMetrics(string kind, Game g)
        {
            var o = new HashSet<string>();
            foreach (var pl in g.Timelines)
            {
                if (pl.Value == null) continue;
                foreach (var st in pl.Value)
                {
                    if (st.Value == null || st.Value.Count == 0) continue;
                    switch (st.Key)
                    {
                        case "damage": o.Add(MET_DAMAGE); break;
                        case "score": o.Add(MET_SCORE); break;
                        case "shots": case "hits": o.Add(MET_HIT); break;
                        case "blocks": case "blocks_ok": o.Add(MET_BLOCK); break;
                        case "ping": o.Add(MET_PING); break;
                        case "fps": o.Add(MET_FPS); break;
                        case "kills": o.Add(MET_KILLS); break;
                        default: o.Add("stream:" + st.Key); break;
                    }
                }
            }
            foreach (var pl in g.Totals)
            {
                if (pl.Value == null || pl.Value.Count == 0) continue;
                o.Add(MET_COMBAT);
                if (pl.Value.ContainsKey("damage")) o.Add(MET_DAMAGE_TOTAL);
                if (pl.Value.ContainsKey("kills")) o.Add(MET_KILLS);
                if (pl.Value.ContainsKey("deaths") && (kind == "ranked" || kind == "casual")) o.Add(MET_KILLS);
            }
            if (g.Xp.Count > 0) o.Add(MET_XP);
            if (g.Gold.Count > 0) o.Add(MET_GOLD);
            if (g.Scores.Count > 0 || g.Picks.Count > 0) o.Add(MET_PLAY);
            // Round 3 L1: a game's end scores are the score race's dots
            // (SessionReportModel.FinishRace) in every mode.
            if (g.Scores.Count > 0) o.Add(MET_SCORE);
            if (g.DurationS > 0f) o.Add(MET_DURATION);
            return o;
        }

        private static void ProvenanceCases(SelfTestResult r)
        {
            // The same-mode pair: the captured 1v2 series carries a damage
            // stream; the same set with that stream taken out carries none.
            const string OVT_DAMAGE = "{\"damage\":[[80.0,0],[160.0,200],[240.0,380]]}";
            int spliced = 0;
            for (int at = OVT_SERIES.IndexOf(OVT_DAMAGE, StringComparison.Ordinal); at >= 0;
                 at = OVT_SERIES.IndexOf(OVT_DAMAGE, at + 1, StringComparison.Ordinal)) spliced++;
            var withDmg = Parse(OVT_SERIES);
            var without = Parse(OVT_SERIES.Replace(OVT_DAMAGE, "{}").Replace("\"available\":[\"damage\"]", "\"available\":[]"));
            bool hasA = false, hasB = false;
            if (withDmg != null) foreach (var g in withDmg.Games) hasA |= RecordedMetrics(withDmg.Kind, g).Contains(MET_DAMAGE);
            if (without != null) foreach (var g in without.Games) hasB |= RecordedMetrics(without.Kind, g).Contains(MET_DAMAGE);
            Check(r, "provenance: a 1v2 set with no damage reads 'not recorded for this set' - its same-mode pair carries damage",
                  spliced == 2 && withDmg != null && without != null && hasA && !hasB
                  && withDmg.Kind == "ovt" && without.Kind == "ovt"
                  && MissingReason("ovt", MET_DAMAGE) == MISSING_SET,
                  "spliced " + spliced + " with " + hasA + " without " + hasB + " reason " + MissingReason("ovt", MET_DAMAGE));
            // Control: a metric no set of the mode can carry reads 'not
            // supported for this mode'; the same metric in a mode that carries
            // it reads 'not recorded for this set'; an unknown kind claims nothing.
            // Since migration 403 (ask 9) 2v2 and 1v2 carry what 1v1 carries
            // except XP, so XP is the one metric left that no set of theirs can
            // carry, and the four pairs that once read 'not supported' (1v2
            // ping and combat counters, 2v2 kills and damage total) now read
            // 'not recorded for this set'.
            int[] got = {
                MissingReason("ovt", MET_XP), MissingReason("team", MET_XP),
                MissingReason("ovt", MET_PING), MissingReason("ovt", MET_COMBAT),
                MissingReason("team", MET_KILLS), MissingReason("team", MET_DAMAGE_TOTAL),
                MissingReason("ranked", MET_PING), MissingReason("casual", MET_KILLS), MissingReason("ffa", MET_SCORE),
                MissingReason("team", MET_HIT), MissingReason("sometime-later", MET_PING),
                MissingReason("team", MET_SCORE), MissingReason("ovt", MET_SCORE),
            };
            int[] want = { MISSING_MODE, MISSING_MODE,
                           MISSING_SET, MISSING_SET, MISSING_SET, MISSING_SET,
                           MISSING_SET, MISSING_SET, MISSING_SET, MISSING_SET, MISSING_SET,
                           MISSING_SET, MISSING_SET };
            bool same = got.Length == want.Length;
            for (int i = 0; same && i < got.Length; i++) same = got[i] == want[i];
            var gs = new List<string>();
            foreach (var x in got) gs.Add(x.ToString(CultureInfo.InvariantCulture));
            Check(r, "provenance (control): a metric no set of the mode can carry reads 'not supported for this mode'",
                  same, "got " + string.Join(",", gs.ToArray()));
            // Round 3 L1: the same-mode pairs for the score race. The captured
            // 2v2 and 1v2 series carry end scores on every game; the same sets
            // with every game's scores emptied carry none, and their race
            // reads 'not recorded for this set' - the mode carries scores.
            foreach (var pair in new[] { new[] { "team", TEAM_SERIES }, new[] { "ovt", OVT_SERIES } })
            {
                int games = 0;
                string stripped = System.Text.RegularExpressions.Regex.Replace(pair[1], "\"scores\":\\{[^}]*\\}",
                    m => { games++; return "\"scores\":{}"; });
                var full = Parse(pair[1]);
                var bare = Parse(stripped);
                bool fullScores = full != null && full.Games.Count > 0, bareScores = false;
                if (full != null) foreach (var g in full.Games) fullScores &= RecordedMetrics(full.Kind, g).Contains(MET_SCORE);
                if (bare != null) foreach (var g in bare.Games) bareScores |= RecordedMetrics(bare.Kind, g).Contains(MET_SCORE);
                Check(r, "provenance: a " + (pair[0] == "team" ? "2v2" : "1v2")
                         + " set with no scores reads 'not recorded for this set' - its same-mode pair carries scores",
                      full != null && bare != null && full.Kind == pair[0] && bare.Kind == pair[0]
                      && games == full.Games.Count && games == bare.Games.Count && fullScores && !bareScores
                      && MissingReason(pair[0], MET_SCORE) == MISSING_SET,
                      "games " + games + " full scores " + fullScores + " bare scores " + bareScores
                      + " reason " + MissingReason(pair[0], MET_SCORE));
            }
            // Every metric a captured set records is one its mode carries -
            // the lists never call a recorded metric unsupported.
            var bad = new List<string>();
            foreach (var fx in new[] { RANKED_SERIES, CASUAL_SESSION, TEAM_SERIES, OVT_SERIES, FFA_LOBBY })
            {
                var e = Parse(fx);
                if (e == null) { bad.Add("unparsed"); continue; }
                foreach (var g in e.Games)
                    foreach (var met in RecordedMetrics(e.Kind, g))
                        if (!ModeCarries(e.Kind, met)) bad.Add(e.Kind + ":" + met);
            }
            Check(r, "provenance: every metric a captured set records is one its mode carries",
                  bad.Count == 0, bad.Count == 0 ? "all carried" : string.Join(" ", bad.ToArray()));
        }

        private static void RobustnessCases(SelfTestResult r)
        {
            var e = Parse(HOSTILE);
            bool whole = e != null && e.Players.Count == 2 && e.Players[0].Name == "Br\"}],{[ace" && e.Players[1].Id == "2"
                         && e.Games.Count == 1 && e.Games[0].Picks.Count == 1 && e.Games[0].Picks[0].Card == "x]}\"{";
            Check(r, "hostile strings: braces and quotes inside a name or card do not split members", whole,
                  e == null ? "null" : e.Players.Count + " players, first=" + (e.Players.Count > 0 ? e.Players[0].Name : "-")
                  + " games=" + e.Games.Count + " picks=" + (e.Games.Count > 0 ? e.Games[0].Picks.Count : -1));
            int p0 = HOSTILE.IndexOf(@"{""id"":""1""", StringComparison.Ordinal);
            int aware = MatchBrace(HOSTILE, p0), blind = BlindMatch(HOSTILE, p0, '{', '}');
            Check(r, "hostile strings (control): a string-blind matcher cuts the first player short", p0 > 0 && blind >= 0
                  && blind < aware && HOSTILE.Substring(p0, aware - p0 + 1).EndsWith(@"""color"":""#fff""}", StringComparison.Ordinal),
                  "player object at " + p0 + ": aware end " + aware + ", blind end " + blind);
            Check(r, "a pick with an empty card is dropped", e != null && e.Games.Count == 1 && e.Games[0].Picks.Count == 1,
                  e == null || e.Games.Count == 0 ? "-" : e.Games[0].Picks.Count + " picks");
            var v2 = Parse(@"{""v"":2,""kind"":""ranked"",""players"":[],""games"":[]}");
            Check(r, "a later version still parses and says so", v2 != null && v2.V == 2, v2 == null ? "null" : "v=" + v2.V);
            bool none = Parse("") == null && Parse("[1,2]") == null && Parse(@"{""v"":1") == null && Parse(null) == null;
            Check(r, "not an envelope: empty, an array, unterminated, null", none, none ? "all null" : "one parsed");
            string s = Str(@"""a\""b\\cA""");
            Check(r, "string escapes decode: quote, backslash, unicode", s == "a\"b\\cA", s);
            bool num = Num("null", -1f) == -1f && Num(@"""5""", -1f) == -1f && Num("2.5", 0f) == 2.5f && Num("true", 0f) == 1f;
            Check(r, "a null or quoted scalar falls back, a number parses", num,
                  Num("null", -1f).ToString(INV) + "," + Num(@"""5""", -1f).ToString(INV) + "," + Num("2.5", 0f).ToString(INV));
        }

        // -- board row 30b: the page's own IMGUI under the report -----------------

        private static void OverlayCases(SelfTestResult r)
        {
            bool open = PageElementMayDraw(true, true, true);
            Check(r, "overlay: an open report stands a search field down", !open, "report open -> " + open);
            bool shown = PageElementMayDraw(true, true, false);
            Check(r, "overlay (control): report closed, page open, field on its surface -> it draws", shown,
                  "report closed -> " + shown);
            bool off = PageElementMayDraw(true, false, false);
            Check(r, "overlay: a field off its surface stays down", !off, "off its surface -> " + off);
            bool shut = PageElementMayDraw(false, true, false);
            Check(r, "overlay: the page closed keeps a field down", !shut, "page closed -> " + shut);
        }

        // -- board row 30c: the builds pages' layout rules -------------------------

        private static void LayoutCases(SelfTestResult r)
        {
            var starts = PackPages(new List<float> { 100f, 100f, 100f, 500f, 50f }, 250f);
            Check(r, "builds: pages pack as many games as fit and a tall one alone",
                  string.Join(",", starts.ConvertAll(x => x.ToString(INV)).ToArray()) == "0,2,3,4",
                  string.Join(",", starts.ConvertAll(x => x.ToString(INV)).ToArray()));
            var many = new List<float>();
            for (int i = 0; i < 30; i++) many.Add(10f);
            var one = PackPages(many, 1000f);
            Check(r, "builds (control): no cap - thirty short games share one page when they fit",
                  one.Count == 1 && one[0] == 0, one.Count + " page(s)");
            int rows;
            var at = FlowChips(new List<float> { 50f, 60f, 70f, 200f, 10f }, 150f, 4f, out rows);
            bool flow = rows == 4 && at[0].X == 0f && at[0].Y == 0f && at[1].X == 54f && at[1].Y == 0f
                        && at[2].X == 0f && at[2].Y == 1f && at[3].Y == 2f && at[4].Y == 3f;
            Check(r, "builds: chips wrap in pick order and a wide chip takes its own row", flow,
                  rows + " rows: " + string.Join(" ", at.ConvertAll(p => p.X.ToString(INV) + "@" + p.Y.ToString(INV)).ToArray()));
        }

        // -- board row 30d: the Totals pages' numbers ------------------------------

        private static void DeriveCases(SelfTestResult r)
        {
            // The ranked series: roster Bravo (0), Alpha (1). Expected values come
            // from the PG seed's own inputs (round winners, who scored first; see
            // the lane notes), not from replaying the encoded stream again.
            var e = Parse(RANKED_SERIES);
            var d = Derive(e, e.Players);
            var b = d.Players[0];
            var a = d.Players[1];
            Check(r, "derive: 1v1 first bloods from the first point of each game",
                  a.FirstBloods == 1 && b.FirstBloods == 2, "Alpha " + a.FirstBloods + ", Bravo " + b.FirstBloods);
            Check(r, "derive: 1v1 longest point streak",
                  a.LongestStreak == 4 && b.LongestStreak == 3, "Alpha " + a.LongestStreak + ", Bravo " + b.LongestStreak);
            Check(r, "derive: 1v1 biggest comeback counts games won only",
                  a.BiggestComeback == 1 && b.BiggestComeback == 0, "Alpha " + a.BiggestComeback + ", Bravo " + b.BiggestComeback);
            Check(r, "derive: 1v1 seconds in the lead (rounds)",
                  Near(a.LeadS, 86f) && Near(b.LeadS, 154f), "Alpha " + F(a.LeadS) + ", Bravo " + F(b.LeadS));
            Check(r, "derive: 1v1 lead changes over the set", d.Set.LeadChanges == 1, "changes " + d.Set.LeadChanges);
            bool ends = d.Moments.Count == 3;
            for (int gi = 0; ends && gi < 3; gi++)
            {
                var mo = d.Moments[gi];
                ends = mo != null && mo.Exact
                       && (int)mo.Rounds[0][mo.Rounds[0].Count - 1].Y == Score(e.Games[gi], B)
                       && (int)mo.Rounds[1][mo.Rounds[1].Count - 1].Y == Score(e.Games[gi], A);
            }
            Check(r, "derive: every game's rounds race ends on its recorded rounds", ends,
                  string.Join(" ", d.Moments.ConvertAll(mo => mo == null ? "null" : mo.Exact
                      ? mo.Rounds[1][mo.Rounds[1].Count - 1].Y.ToString(INV) + "-" + mo.Rounds[0][mo.Rounds[0].Count - 1].Y.ToString(INV)
                      : "inexact").ToArray()));
            Check(r, "derive: points won and lost (1v1)",
                  a.PointsWon == 29 && a.PointsLost == 29 && b.PointsWon == 29 && b.PointsLost == 29,
                  "Alpha " + a.PointsWon + "/" + a.PointsLost + ", Bravo " + b.PointsWon + "/" + b.PointsLost);
            Check(r, "derive: set shortest, longest, average and total time",
                  d.Set.Timed == 3 && Near(d.Set.ShortestS, 106f) && d.Set.ShortestGame == 1 && Near(d.Set.LongestS, 130f)
                  && d.Set.LongestGame == 2 && Near(d.Set.TotalS, 360f) && Near(d.Set.AverageS, 120f),
                  "short " + d.Set.ShortestS.ToString(INV) + "@" + d.Set.ShortestGame + " long " + d.Set.LongestS.ToString(INV)
                  + "@" + d.Set.LongestGame + " total " + d.Set.TotalS.ToString(INV) + " avg " + d.Set.AverageS.ToString(INV));
            Check(r, "derive: the final score counts games won", d.Set.Wins[1] == 2 && d.Set.Wins[0] == 1,
                  "Alpha " + d.Set.Wins[1] + ", Bravo " + d.Set.Wins[0]);
            Check(r, "derive: damage per game in game order",
                  Seq(a.DamageByGame) == "420,260,420" && Seq(b.DamageByGame) == "260,420,260",
                  "Alpha " + Seq(a.DamageByGame) + " Bravo " + Seq(b.DamageByGame));
            Check(r, "derive: 1v1 kills per game are the other fighter's recorded deaths",
                  Seq(a.KillsByGame) == "10,4,10" && Near(a.Kills, 24f) && Seq(b.KillsByGame) == "6,10,8",
                  "Alpha " + Seq(a.KillsByGame) + " (" + F(a.Kills) + ") Bravo " + Seq(b.KillsByGame));
            Check(r, "derive: hit and block rate per game",
                  Seq(a.HitPctByGame) == "50,27.8,50" && Seq(a.BlockPctByGame) == "66.7,33.3,66.7",
                  "hit " + Seq(a.HitPctByGame) + " block " + Seq(a.BlockPctByGame));
            Check(r, "derive: cards picked count every pick of the player",
                  a.CardsPicked == 1 && b.CardsPicked == 1 && a.Games == 3, "Alpha " + a.CardsPicked + " in " + a.Games + " games");
            Check(r, "derive: gold and XP this set are the server's totals",
                  a.Gold == 29 && b.Gold == 7 && a.Xp == 122 && b.Xp == 112,
                  "Alpha " + a.Gold + "g " + a.Xp + "xp, Bravo " + b.Gold + "g " + b.Xp + "xp");
            Check(r, "derive: per-game gold and XP in game order",
                  Seq(a.GoldByGame) == "2,-,2" && Seq(b.GoldByGame) == "-,2,-" && Seq(a.XpByGame) == "45,32,45",
                  "gold " + Seq(a.GoldByGame) + " / " + Seq(b.GoldByGame) + " xp " + Seq(a.XpByGame));

            var legacy = Parse(@"{""v"":1,""kind"":""ranked"",""players"":[{""id"":""1""},{""id"":""2""}],""games"":[{""match_id"":""m"",""scores"":{""1"":5,""2"":3}}],""set_summary"":{""gold"":{""1"":12}}}");
            var ld = Derive(legacy, legacy.Players);
            var totals = Parse(@"{""v"":1,""kind"":""ranked"",""players"":[{""id"":""1""},{""id"":""2""}],""games"":[{""match_id"":""m"",""scores"":{""1"":5,""2"":3}}],""set_summary"":{""gold"":{""1"":12},""gold_total"":{""1"":20},""xp_total"":{""1"":70}}}");
            var td = Derive(totals, totals.Players);
            Check(r, "derive (control): without the totals the legacy gold shows and XP is omitted",
                  ld.Players[0].Gold == 12 && ld.Players[0].Xp == null && td.Players[0].Gold == 20 && td.Players[0].Xp == 70,
                  "legacy " + ld.Players[0].Gold + "g " + (ld.Players[0].Xp == null ? "no xp" : "xp") + "; totals " + td.Players[0].Gold + "g " + td.Players[0].Xp + "xp");

            var ok = ReplayTwoSided(new List<Pt> { new Pt(6f, 1f), new Pt(12f, 2f) }, new List<Pt> { new Pt(6f, 0f), new Pt(12f, 0f) }, 1, 0, 20f);
            var bad = ReplayTwoSided(new List<Pt> { new Pt(6f, 1f), new Pt(12f, 4f) }, new List<Pt> { new Pt(6f, 0f), new Pt(12f, 0f) }, 2, 0, 20f);
            Check(r, "derive (control): a stream that skips a point is not replayed", ok.Exact && !bad.Exact && bad.FirstScorer == -1,
                  "one point per event: " + ok.Exact + "; a two-point jump: " + bad.Exact);

            var t = Parse(TEAM_SERIES);
            var td2 = Derive(t, t.Players);
            Check(r, "derive: 2v2 points lost are the other side's points",
                  td2.Players[0].PointsWon == 20 && td2.Players[0].PointsLost == 10 && td2.Players[2].PointsWon == 10
                  && td2.Players[2].PointsLost == 20,
                  "team 1 " + td2.Players[0].PointsWon + "/" + td2.Players[0].PointsLost + ", team 2 "
                  + td2.Players[2].PointsWon + "/" + td2.Players[2].PointsLost);
            Check(r, "derive: a 2v2 series captured before its point streams has no first blood, streak, comeback or lead",
                  td2.Players[0].FirstBloods == null && td2.Players[0].LongestStreak == null && td2.Players[0].BiggestComeback == null
                  && td2.Players[0].LeadS == null && td2.Set.LeadChanges == -1 && td2.Set.Wins[0] == 2 && td2.Set.Wins[2] == 0,
                  "first blood " + (td2.Players[0].FirstBloods == null ? "omitted" : "shown") + ", wins " + td2.Set.Wins[0] + "-" + td2.Set.Wins[2]);

            var f = Parse(FFA_LOBBY);
            var fd = Derive(f, f.Players);
            Check(r, "derive: an FFA player's games count only the games they played",
                  fd.Players[0].Games == 3 && fd.Players[2].Games == 2 && fd.Players[3].Games == 1 && fd.Players[4].Games == 1,
                  "Alpha " + fd.Players[0].Games + ", Delta " + fd.Players[2].Games + ", Echo " + fd.Players[3].Games + ", Charlie " + fd.Players[4].Games);
            Check(r, "derive: FFA has no points lost and its games are won by the top score",
                  fd.Players[0].PointsLost == null && fd.Set.Wins[0] == 2 && fd.Set.Wins[1] == 1,
                  "points lost " + (fd.Players[0].PointsLost == null ? "omitted" : "shown") + ", wins Alpha " + fd.Set.Wins[0] + " Bravo " + fd.Set.Wins[1]);
        }

        private static bool Near(float? v, float want) => v.HasValue && Math.Abs(v.Value - want) < 0.05f;

        private static string F(float? v) => v.HasValue ? v.Value.ToString("0.#", INV) : "-";

        private static string Seq(List<float?> xs) => string.Join(",", xs.ConvertAll(F).ToArray());

        // -- board row 30e: the race axis ------------------------------------------

        private static void RaceCases(SelfTestResult r)
        {
            var f = Parse(FFA_LOBBY);
            var noTarget = new Game();
            Check(r, "race: 1v1, 2v2 and 1v2 play to 5 rounds, FFA to its lobby's recorded target, unknown when none is recorded",
                  WinTarget("ranked", null) == 5 && WinTarget("team", null) == 5 && WinTarget("ovt", null) == 5
                  && WinTarget("ffa", f.Games[0]) == 3 && WinTarget("ffa", noTarget) == TARGET_UNKNOWN,
                  "ffa lobby " + WinTarget("ffa", f.Games[0]) + ", ffa with no settings " + WinTarget("ffa", noTarget));
            // Round 2 M2: the axis of a race whose target is not recorded ends at
            // the top recorded score (a first-to-3 historical game reads 3, not
            // a guessed 5) and the unknown games are counted for the view's note.
            int uOnly, uMixed, uKnown, uV1;
            var hist = new Game();
            hist.Scores[A] = 3; hist.Scores[B] = 1;
            float topOnly = RaceTop("ffa", new List<Game> { hist }, 3f, out uOnly);
            float topMixed = RaceTop("ffa", new List<Game> { f.Games[0], hist }, 2f, out uMixed);
            float topKnown = RaceTop("ffa", f.Games, 3f, out uKnown);
            float topV1 = RaceTop("ranked", new List<Game> { new Game() }, 4f, out uV1);
            Check(r, "race: an FFA game with no recorded target draws no race to a guessed number and is counted unknown",
                  topOnly == 3f && uOnly == 1 && topMixed == 3f && uMixed == 1 && topKnown == 3f && uKnown == 0 && topV1 == 5f && uV1 == 0,
                  "unknown only " + topOnly.ToString(INV) + "/" + uOnly + ", mixed " + topMixed.ToString(INV) + "/" + uMixed
                  + ", recorded 3 " + topKnown.ToString(INV) + "/" + uKnown + ", 1v1 " + topV1.ToString(INV) + "/" + uV1);
            var seven = new Game { ScoreTarget = 7 };
            int u7;
            float top7 = RaceTop("ffa", new List<Game> { seven }, 2f, out u7);
            Check(r, "race (control): a recorded target is the axis even above the scores",
                  top7 == 7f && u7 == 0, "target 7, top score 2 -> " + top7.ToString(INV) + "/" + u7);
            var v1 = RoundsSeries(new List<Pt> { new Pt(1f, 1f), new Pt(2f, 2f), new Pt(3f, 3f), new Pt(4f, 4f), new Pt(5f, 9f) }, RaceDivisor("ranked"), false);
            var ff = RoundsSeries(new List<Pt> { new Pt(1f, 0.5f), new Pt(2f, 1f), new Pt(3f, 1.5f), new Pt(4f, 3f) }, RaceDivisor("ffa"), false);
            var thin = RoundsSeries(new List<Pt> { new Pt(1f, 1f), new Pt(2f, 3f) }, RaceDivisor("casual"), true);
            string sv = string.Join(",", v1.ConvertAll(p => p.Y.ToString(INV)).ToArray());
            string sf = string.Join(",", ff.ConvertAll(p => p.Y.ToString(INV)).ToArray());
            string st = string.Join(",", thin.ConvertAll(p => p.Y.ToString(INV)).ToArray());
            Check(r, "race: a 1v1 value of rounds*2+points plots its rounds, FFA floors its half points",
                  sv == "0,1,1,2,4" && sf == "0,1,1,3" && st == "0.5,1.5",
                  "1v1 " + sv + " ffa " + sf + " thin " + st);
            var teamRounds = RoundsSeries(new List<Pt> { new Pt(1f, 2f), new Pt(2f, 3f) }, RaceDivisor("team"), false);
            Check(r, "race: 2v2 and 1v2 streams race as 1v1's (ask 9: the recorder's rounds*2+points pairs)",
                  RaceDivisor("team") == 2f && RaceDivisor("ovt") == 2f && teamRounds.Count == 2 && teamRounds[0].Y == 1f && teamRounds[1].Y == 1f
                  && RaceDivisor("ranked") == 2f && RaceDivisor("ffa") == 1f,
                  "team " + RaceDivisor("team").ToString(INV) + ", ovt " + RaceDivisor("ovt").ToString(INV) + ", team rounds " + teamRounds.Count);
            var e = Parse(RANKED_SERIES);
            bool ends = e.Games.Count == 3;
            var got = new List<string>();
            foreach (var g in e.Games)
                foreach (var id in new[] { A, B })
                {
                    var rs = RoundsSeries(Stream(g, id, "score"), RaceDivisor(e.Kind), false);
                    int last = rs.Count == 0 ? -1 : (int)rs[rs.Count - 1].Y;
                    got.Add(last.ToString(INV) + "/" + Score(g, id).ToString(INV));
                    ends &= last == Score(g, id);
                }
            Check(r, "race: every 1v1 game's rounds line ends on its recorded rounds", ends, string.Join(" ", got.ToArray()));
        }

        // Board row 30g: the broadcaster's page dwell, its walk over every
        // page, and the anchor of the watched set's report.
        private static void BroadcastCases(SelfTestResult r)
        {
            float a = BroadcastPageDwell(0f), b = BroadcastPageDwell(-2f), c = BroadcastPageDwell(float.NaN);
            float lo = BroadcastPageDwell(1f), hi = BroadcastPageDwell(1000f), mid = BroadcastPageDwell(20f);
            Check(r, "broadcast: the page dwell defaults to 12 s and is held to 3-300 s",
                  a == 12f && b == 12f && c == 12f && lo == 3f && hi == 300f && mid == 20f,
                  "0->" + a.ToString(INV) + " -2->" + b.ToString(INV) + " NaN->" + c.ToString(INV) + " 1->" + lo.ToString(INV)
                  + " 1000->" + hi.ToString(INV) + " 20->" + mid.ToString(INV));

            int pages = FIXED_PAGES_FOR_TEST + 3;
            var seen = new List<string>();
            int p = 0, guard = 0;
            seen.Add("0");
            while (guard++ < 100)
            {
                p = BroadcastNextPage(p, pages);
                if (p < 0) break;
                seen.Add(p.ToString(INV));
            }
            bool every = seen.Count == pages;
            for (int i = 0; every && i < seen.Count; i++) every = seen[i] == i.ToString(INV);
            bool shrunk = BroadcastNextPage(7, 5) == -1 && BroadcastNextPage(4, 5) == -1 && BroadcastNextPage(-1, 5) == -1;
            Check(r, "broadcast: the walk shows every page once, in order, then ends",
                  every && shrunk, "walked " + string.Join(",", seen.ToArray()) + " of " + pages + "; shrunk " + shrunk);

            var t0 = new DateTime(2026, 9, 1, 12, 0, 0, DateTimeKind.Utc);
            var roster = new List<string> { "76561190000000001", "76561190000000002", "76561190000000003" };
            var older = AnchorAt("1b8f0a52-0f27-4c3e-9d57-4d0e3a1c0001", t0.AddMinutes(10), roster[0], roster[1]);
            var newest = AnchorAt("1b8f0a52-0f27-4c3e-9d57-4d0e3a1c0002", t0.AddMinutes(30), roster[1], roster[2]);
            var late = AnchorAt("1b8f0a52-0f27-4c3e-9d57-4d0e3a1c0003", t0.AddMinutes(90), roster[0], roster[1]);
            var notUuid = AnchorAt("123", t0.AddMinutes(40), roster[0], roster[1]);
            string v1, v2;
            var pick = NewestAnchor(new List<AnchorGame> { older, notUuid, late, newest }, t0, t0.AddMinutes(60), roster[0], roster, out v1);
            var pick2 = NewestAnchor(new List<AnchorGame> { older }, t0, t0.AddMinutes(60), roster[0], roster, out v2);
            Check(r, "broadcast: the anchor is the newest in-window game and its viewer played it",
                  pick == newest && v1 == roster[1] && pick2 == older && v2 == roster[0],
                  "anchor " + (pick == null ? "none" : pick.Id.Substring(pick.Id.Length - 4)) + " viewer "
                  + (v1 == null ? "none" : "roster[" + roster.IndexOf(v1) + "]")
                  + "; older alone: " + (pick2 == null ? "none" : pick2.Id.Substring(pick2.Id.Length - 4))
                  + " viewer " + (v2 == null ? "none" : "roster[" + roster.IndexOf(v2) + "]"));

            string v3;
            var ghost = AnchorAt("1b8f0a52-0f27-4c3e-9d57-4d0e3a1c0004", t0.AddMinutes(20), "76561190000000009");
            var none = NewestAnchor(new List<AnchorGame> { ghost }, t0, t0.AddMinutes(60), roster[0], roster, out v3);
            Check(r, "broadcast (control): no anchor when nobody of the roster played the newest game",
                  none == null && v3 == null, none == null ? "no anchor" : "anchor " + none.Id);

            // Round 2 M3: a fake stream that goes down DURING the report fetch.
            // The fetch starts while live; every outcome of it - success (a
            // model), an HTTP failure and the timeout (both: no model, the
            // screens' fallback) - asks the stream again and defers.
            bool live = true;
            int asked = 0;
            Func<bool> stream = () => { asked++; return live; };
            bool started = PlaybackMayStart(stream, false);
            live = false;
            int okDown = PlaybackAfterFetch(true, stream, false);
            int failDown = PlaybackAfterFetch(false, stream, false);
            int timeoutDown = PlaybackAfterFetch(false, stream, false);
            int askedDown = asked;
            Check(r, "broadcast: a stream that dies during the report fetch defers success, failure and timeout alike",
                  started && okDown == PLAYBACK_DEFER && failDown == PLAYBACK_DEFER && timeoutDown == PLAYBACK_DEFER && askedDown == 4,
                  "started " + started + "; after the stream went down: success " + okDown + ", failure " + failDown
                  + ", timeout " + timeoutDown + "; stream asked " + askedDown + " times");
            live = true;
            int okUp = PlaybackAfterFetch(true, stream, false), failUp = PlaybackAfterFetch(false, stream, false);
            live = false;
            int devDown = PlaybackAfterFetch(true, stream, true);
            Func<bool> broken = () => { throw new InvalidOperationException("no stream info"); };
            int thrown = PlaybackAfterFetch(true, broken, false);
            // Round 2 M4: the TestWatchedSet lever runs only against a local
            // test api - never the public host or the LAN addresses of the
            // backend boxes and the edge.
            var refused = new List<string>();
            foreach (var url in new[] { "https://competitive-rounds.duckdns.org:8444", "http://competitive-rounds.duckdns.org:8443",
                                        "http://192.168.72.102:8443", "http://192.168.72.199:8443", "http://192.168.72.90:8443",
                                        "http://127.0.0.1.evil.example:8611", "http://user@127.0.0.1:8611", "ftp://127.0.0.1/", "", null })
            {
                string h;
                if (!DevLeverApiAllowed(url, out h)) refused.Add(url ?? "null");
            }
            Check(r, "broadcast: the watched-set lever refuses production and every non-local api",
                  refused.Count == 10, "refused " + refused.Count + " of 10: " + string.Join(" ", refused.ToArray()));
            var allowed = new List<string>();
            foreach (var url in new[] { "http://127.0.0.1:8611", "http://localhost:8611", "http://[::1]:8611", "https://127.0.0.2:9000" })
            {
                string h;
                if (DevLeverApiAllowed(url, out h)) allowed.Add(h);
            }
            Check(r, "broadcast (control): a local test api is allowed",
                  allowed.Count == 4, "allowed " + string.Join(" ", allowed.ToArray()));
            Check(r, "broadcast (control): a live stream plays the report or the screens; the dev entry plays down; a probe that throws defers",
                  okUp == PLAYBACK_REPORT && failUp == PLAYBACK_SCREENS && devDown == PLAYBACK_REPORT && thrown == PLAYBACK_DEFER,
                  "live: success " + okUp + ", failure " + failUp + "; dev entry down " + devDown + "; throwing probe " + thrown);

            // Round 4 LOW 2: report-status answers the account's watch GRANT,
            // the only tuple the report read accepts; the broadcaster adopts
            // it whole (mode and roster together) or not at all.
            string m2, mf, m1;
            string[] i2, iF, i1;
            bool t2 = StatusTarget("2v2", A + "," + C + "," + B + "," + D, out m2, out i2);
            bool tf = StatusTarget(" FFA ", A + ", " + B + "," + E, out mf, out iF);
            bool t1 = StatusTarget("1v1", B + "," + A, out m1, out i1);
            Check(r, "broadcast: a status answer replaces the target as its granted tuple, mode and roster together",
                  t2 && m2 == "2v2" && string.Join(",", i2) == A + "," + C + "," + B + "," + D
                  && tf && mf == "ffa" && string.Join(",", iF) == A + "," + B + "," + E
                  && t1 && m1 == "1v1" && string.Join(",", i1) == B + "," + A,
                  "2v2 " + t2 + " " + m2 + " " + i2.Length + "; ffa " + tf + " " + mf + " " + iF.Length + "; 1v1 " + t1 + " " + m1 + " " + i1.Length);
            var kept = new List<string>();
            foreach (var mode in new[] { "", null, "1v2", "ovt", "3v3" })
            {
                string pm;
                string[] ids;
                if (!StatusTarget(mode, A + "," + B + "," + C, out pm, out ids) && pm == "" && ids.Length == 0)
                    kept.Add(mode == null ? "null" : "'" + mode + "'");
            }
            Check(r, "broadcast: a status roster without a mode the broadcaster plays is never adopted under the old mode",
                  kept.Count == 5, "target kept for " + kept.Count + " of 5: " + string.Join(" ", kept.ToArray()));
            string pa, pb, pc, pd;
            string[] ia, ib, ic, id4;
            bool three = StatusTarget("1v1", A + "," + B + "," + C, out pa, out ia);
            bool twice = StatusTarget("1v1", A + "," + A, out pb, out ib);
            bool one = StatusTarget("ffa", A, out pc, out ic);
            bool gaps = StatusTarget("1v1", "," + A + ",," + B + ",", out pd, out id4);
            Check(r, "broadcast: a 1v1 status answer names exactly two distinct players",
                  !three && !twice && !one && gaps && string.Join(",", id4) == A + "," + B,
                  "1v1 of three " + three + "; 1v1 of one player twice " + twice + "; ffa of one " + one
                  + "; 1v1 with empty entries " + gaps + " (" + id4.Length + " ids)");
        }

        private const int FIXED_PAGES_FOR_TEST = 6;

        private static AnchorGame AnchorAt(string id, DateTime end, params string[] played)
        {
            var g = new AnchorGame { Id = id, End = end };
            g.Played.AddRange(played);
            return g;
        }

        // -- ask 9 stage C: sides, the two-sided replay, the rolling window --------

        private static string Env(string kind, string players, string games) =>
            @"{""v"":1,""kind"":""" + kind + @""",""players"":[" + players + @"],""games"":[" + games + "]}";

        private static string Pl(string id, string name, int team) =>
            @"{""id"":""" + id + @""",""name"":""" + name + @""",""color"":""#99B3E6"",""team"":" + (team > 0 ? team.ToString(INV) : "null") + "}";

        // A 2v2 game of 110 s, side 1 (Alpha, Charlie) over side 2 (Bravo, Delta)
        // 3-2: the recorder's pairs, one per point, side 1's stream on Alpha only
        // and side 2's on Delta only (the first member with a stream carries it).
        private const string TEAM_PAIRS_1 = "[[10,1],[20,2],[30,2],[40,2],[50,2],[60,2],[70,3],[80,4],[90,5],[100,6]]";
        private const string TEAM_PAIRS_2 = "[[10,0],[20,0],[30,1],[40,2],[50,3],[60,4],[70,4],[80,4],[90,4],[100,4]]";
        private static readonly string TEAM_STREAMED = Env("team",
            Pl(A, "Alpha", 1) + "," + Pl(C, "Charlie", 1) + "," + Pl(B, "Bravo", 2) + "," + Pl(D, "Delta", 2),
            @"{""match_id"":""t1"",""duration_s"":110,""scores"":{""" + A + @""":3,""" + C + @""":3,""" + B + @""":2,""" + D + @""":2},"
            + @"""points"":{""" + A + @""":6,""" + C + @""":6,""" + B + @""":4,""" + D + @""":4},""available"":[""score""],"
            + @"""timelines"":{""" + A + @""":{""score"":" + TEAM_PAIRS_1 + @"},""" + C + @""":{},""" + B + @""":{},""" + D + @""":{""score"":" + TEAM_PAIRS_2 + "}},"
            + @"""totals"":{""" + A + @""":{""kills"":5,""deaths"":2},""" + C + @""":{""kills"":3,""deaths"":4},"
            + @"""" + B + @""":{""kills"":4,""deaths"":3},""" + D + @""":{""kills"":2,""deaths"":5}}}");

        // A 1v2 game with deaths but no kills counters: the solo's kills are the
        // duo's deaths; a duo member's cannot be told from its partner's.
        private static readonly string OVT_DEATHS = Env("ovt",
            Pl(A, "Alpha", 1) + "," + Pl(B, "Bravo", 2) + "," + Pl(C, "Charlie", 2),
            @"{""match_id"":""o1"",""duration_s"":90,""scores"":{""" + A + @""":5,""" + B + @""":2,""" + C + @""":2},"
            + @"""totals"":{""" + A + @""":{""deaths"":4},""" + B + @""":{""deaths"":3},""" + C + @""":{""deaths"":2}}}");

        // Two 1v2 games: the solo's kills recorded in the first, derived from the
        // duo's deaths in the second (round 1 M1: the set total adds both).
        private static readonly string OVT_MIXED = Env("ovt",
            Pl(A, "Alpha", 1) + "," + Pl(B, "Bravo", 2) + "," + Pl(C, "Charlie", 2),
            @"{""match_id"":""o1"",""duration_s"":90,""scores"":{""" + A + @""":5,""" + B + @""":2,""" + C + @""":2},"
            + @"""totals"":{""" + A + @""":{""kills"":4,""deaths"":1},""" + B + @""":{""deaths"":3},""" + C + @""":{""deaths"":2}}},"
            + @"{""match_id"":""o2"",""duration_s"":80,""scores"":{""" + A + @""":3,""" + B + @""":5,""" + C + @""":5},"
            + @"""totals"":{""" + A + @""":{""deaths"":4},""" + B + @""":{""deaths"":1},""" + C + @""":{""deaths"":2}}}");

        private static string SideText(IList<Side> sides)
        {
            var parts = new List<string>();
            foreach (var s in sides)
            {
                var slots = new List<string>();
                foreach (int pi in s.Slots) slots.Add(pi.ToString(INV));
                parts.Add(s.Team.ToString(INV) + ":" + string.Join("+", slots.ToArray()));
            }
            return string.Join(" ", parts.ToArray());
        }

        private static void SidesCases(SelfTestResult r)
        {
            var ranked = Parse(RANKED_SERIES);
            var team = Parse(TEAM_SERIES);
            var ovt = Parse(OVT_SERIES);
            var ffa = Parse(FFA_LOBBY);
            if (ranked == null || team == null || ovt == null || ffa == null) { Check(r, "sides: the fixtures parse", false, "null"); return; }
            string sr = SideText(Sides(ranked.Kind, ranked.Players)), st = SideText(Sides(team.Kind, team.Players)),
                   so = SideText(Sides(ovt.Kind, ovt.Players)), sf = SideText(Sides(ffa.Kind, ffa.Players));
            Check(r, "sides: a 1v1 is two sides of one, 2v2 two teams of two, 1v2 the solo and the duo, FFA one side per player",
                  sr == "1:0 2:1" && st == "1:0+1 2:2+3" && so == "1:0 2:1+2" && sf == "1:0 2:1 3:2 4:3 5:4",
                  "1v1 [" + sr + "] 2v2 [" + st + "] 1v2 [" + so + "] ffa [" + sf + "]");
            var ffa2 = Parse(Env("ffa", Pl(A, "Alpha", 0) + "," + Pl(B, "Bravo", 0), @"{""match_id"":""f"",""scores"":{""" + A + @""":3,""" + B + @""":1}}"));
            bool pairNotSides = ffa2 != null && !TwoSided(ffa2.Kind, Sides(ffa2.Kind, ffa2.Players))
                                && TwoSided(ranked.Kind, Sides(ranked.Kind, ranked.Players)) && TwoSided(team.Kind, Sides(team.Kind, team.Players))
                                && TwoSided(ovt.Kind, Sides(ovt.Kind, ovt.Players)) && !TwoSided(ffa.Kind, Sides(ffa.Kind, ffa.Players));
            Check(r, "sides: an FFA of two is not two-sided; 1v1, 2v2 and 1v2 are", pairNotSides,
                  ffa2 == null ? "ffa pair unparsed" : "ffa pair two-sided " + TwoSided(ffa2.Kind, Sides(ffa2.Kind, ffa2.Players)));
            var idx = SideIndex(Sides(team.Kind, team.Players), team.Players.Count);
            Check(r, "sides: the roster-to-side map", idx.Length == 4 && idx[0] == 0 && idx[1] == 0 && idx[2] == 1 && idx[3] == 1,
                  string.Join(",", Array.ConvertAll(idx, x => x.ToString(INV))));

            var e = Parse(TEAM_STREAMED);
            if (e == null || e.Games.Count != 1) { Check(r, "sides: the streamed 2v2 parses", false, "null"); return; }
            var sides = Sides(e.Kind, e.Players);
            var g = e.Games[0];
            var s1 = SideStream(g, e.Players, sides[0], "score");
            var s2 = SideStream(g, e.Players, sides[1], "score");
            Check(r, "sides: a side's stream is its first member's that has one", s1 != null && s1.Count == 10 && s2 != null && s2.Count == 10
                  && s1[1].Y == 2f && s2[9].Y == 4f,
                  "side 1 " + (s1 == null ? "none" : s1.Count.ToString(INV)) + ", side 2 " + (s2 == null ? "none" : s2.Count.ToString(INV)));
            int a1, a2, ia, ib;
            bool both = SideScores(e.Kind, g, e.Players, sides, out a1, out a2, out ia, out ib);
            Check(r, "sides: a 2v2 game's pair of scores names each side's first playing member", both && a1 == 3 && a2 == 2 && ia == 0 && ib == 2,
                  a1 + "-" + a2 + " at " + ia + "/" + ib);
            var d = Derive(e, e.Players);
            var al = d.Players[0];
            var br = d.Players[2];
            Check(r, "sides: a 2v2 replays its point events - first blood, streaks, lead and comeback per side, shared by teammates",
                  d.Set.LeadChanges == 2 && al.FirstBloods == 1 && br.FirstBloods == 0 && al.LongestStreak == 4 && br.LongestStreak == 4
                  && Near(al.LeadS, 30f) && Near(br.LeadS, 20f) && al.BiggestComeback == 1 && br.BiggestComeback == 0
                  && d.Players[1].FirstBloods == 1 && Near(d.Players[1].LeadS, 30f),
                  "changes " + d.Set.LeadChanges + " fb " + al.FirstBloods + "/" + br.FirstBloods + " streak " + al.LongestStreak + "/" + br.LongestStreak
                  + " lead " + F(al.LeadS) + "/" + F(br.LeadS) + " comeback " + al.BiggestComeback + "/" + br.BiggestComeback);
            Check(r, "sides: 2v2 kills and deaths per player come from the totals",
                  Near(al.Kills, 5f) && Seq(al.KillsByGame) == "5" && Seq(al.DeathsByGame) == "2" && Near(d.Players[3].Kills, 2f) && Seq(d.Players[3].DeathsByGame) == "5",
                  "Alpha " + F(al.Kills) + "k " + Seq(al.DeathsByGame) + "d, Delta " + F(d.Players[3].Kills) + "k " + Seq(d.Players[3].DeathsByGame) + "d");
            Check(r, "sides: 2v2 wins, points won and lost per side", d.Set.Wins[0] == 1 && d.Set.Wins[1] == 1 && d.Set.Wins[2] == 0 && d.Set.Wins[3] == 0
                  && al.PointsWon == 6 && al.PointsLost == 4 && br.PointsWon == 4 && br.PointsLost == 6,
                  "wins " + d.Set.Wins[0] + d.Set.Wins[1] + d.Set.Wins[2] + d.Set.Wins[3] + " Alpha " + al.PointsWon + "/" + al.PointsLost + " Bravo " + br.PointsWon + "/" + br.PointsLost);
            var tie = new Game();
            tie.Scores[A] = 2; tie.Scores[C] = 2; tie.Scores[B] = 2; tie.Scores[D] = 2;
            var f0 = Parse(FFA_LOBBY);
            Check(r, "sides: the winner of a game is the higher side, the unique top scorer in FFA, nobody on a tie",
                  Winner(e.Kind, g, e.Players, sides) == 0 && Winner(e.Kind, tie, e.Players, sides) == -1
                  && f0 != null && Winner(f0.Kind, f0.Games[0], f0.Players, Sides(f0.Kind, f0.Players)) == 0
                  && Winner(f0.Kind, f0.Games[1], f0.Players, Sides(f0.Kind, f0.Players)) == 1,
                  "2v2 " + Winner(e.Kind, g, e.Players, sides) + " tie " + Winner(e.Kind, tie, e.Players, sides)
                  + " ffa g1 " + (f0 == null ? -9 : Winner(f0.Kind, f0.Games[0], f0.Players, Sides(f0.Kind, f0.Players))));
            var mo = d.Moments[0];
            Check(r, "sides: the 2v2 rounds race ends on each side's recorded rounds", mo != null && mo.Exact
                  && mo.Rounds[0][mo.Rounds[0].Count - 1].Y == 3f && mo.Rounds[1][mo.Rounds[1].Count - 1].Y == 2f,
                  mo == null ? "null" : mo.Exact ? mo.Rounds[0][mo.Rounds[0].Count - 1].Y.ToString(INV) + "-" + mo.Rounds[1][mo.Rounds[1].Count - 1].Y.ToString(INV) : "inexact");

            var o = Parse(OVT_DEATHS);
            var od = o == null ? null : Derive(o, o.Players);
            Check(r, "sides: a 1v2 solo's kills are the duo's deaths; a duo member's are not derivable",
                  od != null && Near(od.Players[0].Kills, 5f) && Seq(od.Players[0].KillsByGame) == "5" && od.Players[1].Kills == null
                  && Seq(od.Players[1].KillsByGame) == "-" && Seq(od.Players[1].DeathsByGame) == "3",
                  od == null ? "unparsed" : "solo " + F(od.Players[0].Kills) + ", duo " + F(od.Players[1].Kills) + " deaths " + Seq(od.Players[1].DeathsByGame));

            var mx = Parse(OVT_MIXED);
            var mxd = mx == null ? null : Derive(mx, mx.Players);
            Check(r, "sides: a 1v2 solo's set kills add the recorded and the derived games",
                  mxd != null && Seq(mxd.Players[0].KillsByGame) == "4,3" && Near(mxd.Players[0].Kills, 7f) && mxd.Players[1].Kills == null,
                  mxd == null ? "unparsed" : "solo " + Seq(mxd.Players[0].KillsByGame) + " = " + F(mxd.Players[0].Kills) + ", duo " + F(mxd.Players[1].Kills));

            // The O(n) rolling pass equals the sample-by-sample definition.
            var cum = new List<Pt>();
            float acc = 0f;
            for (int i = 0; i < 40; i++) { acc += (i * 7) % 11; cum.Add(new Pt(3f * (i + 1), acc)); }
            var fast = Rolling(cum, 15f);
            bool rollOk = fast.Count == cum.Count;
            for (int i = 0; rollOk && i < cum.Count; i++)
            {
                float t = cum[i].X;
                float want = Math.Max(0f, (cum[i].Y - At(cum, t - 15f)) / Math.Min(15f, Math.Max(t, 1f)));
                rollOk = Math.Abs(fast[i].Y - want) < 1e-3f && fast[i].X == t;
            }
            var hits = new List<Pt>();
            float hc = 0f;
            for (int i = 0; i < 40; i++) { hc += (i % 3 == 0) ? 1f : 0f; hits.Add(new Pt(3f * (i + 1), hc)); }
            var ratio = RollingRatio(hits, cum, 15f, 3f);
            bool ratioOk = ratio.Count > 0;
            int k = 0;
            for (int i = 0; ratioOk && i < cum.Count; i++)
            {
                float t = cum[i].X, dd = cum[i].Y - At(cum, t - 15f);
                if (dd < 3f) continue;
                float want = Math.Max(0f, Math.Min(100f, 100f * (At(hits, t) - At(hits, t - 15f)) / dd));
                ratioOk = k < ratio.Count && Math.Abs(ratio[k].Y - want) < 1e-2f && ratio[k].X == t;
                k++;
            }
            ratioOk &= k == ratio.Count;
            Check(r, "rolling: the one-pass window equals the per-sample definition for rates and ratios", rollOk && ratioOk,
                  "rates " + rollOk + " (" + fast.Count + ") ratios " + ratioOk + " (" + ratio.Count + ")");
            var sparse = new List<Pt> { new Pt(6f, 1f), new Pt(12f, 2f), new Pt(18f, 3f), new Pt(24f, 4f) };
            Check(r, "rolling: the window follows a decimated stride (five median gaps) and never shrinks below the minimum",
                  StrideWindow(cum, 15f) == 15f && StrideWindow(sparse, 15f) == 30f && StrideWindow(new List<Pt> { new Pt(1f, 1f) }, 15f) == 15f,
                  "3 s grid " + StrideWindow(cum, 15f).ToString(INV) + ", 6 s grid " + StrideWindow(sparse, 15f).ToString(INV));
            Check(r, "rolling: the median gap is the stream's stride; a gap past 1.5 strides is a skipped sample",
                  MedianGap(cum) == 3f && MedianGap(sparse) == 6f && MedianGap(new List<Pt> { new Pt(1f, 1f) }) == 0f && 1.5f * MedianGap(cum) < 6f,
                  "3 s grid " + MedianGap(cum).ToString(INV) + ", 6 s grid " + MedianGap(sparse).ToString(INV));
        }

        /// <summary>The per-sample definition the rules' one-pass AtFrom is held
        /// to: value of a cumulative series at time x, 0 at or before the origin,
        /// linear between samples, held after the last one (ask 9 stage C; a test
        /// oracle, so it lives in the harness half).</summary>
        private static float At(List<Pt> s, float x)
        {
            if (s == null || s.Count == 0 || x <= 0f) return 0f;
            float px = 0f, pv = 0f;
            for (int i = 0; i < s.Count; i++)
            {
                if (x <= s[i].X)
                {
                    float span = s[i].X - px;
                    return span <= 0f ? s[i].Y : pv + (s[i].Y - pv) * ((x - px) / span);
                }
                px = s[i].X; pv = s[i].Y;
            }
            return s[s.Count - 1].Y;
        }

        private static void ColourCases(SelfTestResult r)
        {
            // The validated slots are fixed points of the snap; a pastel keeps its
            // hue and lands in the band; white stays a grey; a hex parses both ways.
            bool fixedPoints = true;
            var moved = new List<string>();
            foreach (var hex in SLOT_HEX)
            {
                float cr, cg, cb;
                if (!ParseHex(hex, out cr, out cg, out cb)) { fixedPoints = false; moved.Add(hex + " unparsed"); continue; }
                float r2 = cr, g2 = cg, b2 = cb;
                SnapTint(ref r2, ref g2, ref b2);
                if (Math.Abs(r2 - cr) > 2.5f / 255f || Math.Abs(g2 - cg) > 2.5f / 255f || Math.Abs(b2 - cb) > 2.5f / 255f)
                {
                    fixedPoints = false;
                    moved.Add(hex + "->" + ToHex(r2, g2, b2));
                }
            }
            Check(r, "colour: the eight validated slots are fixed points of the band snap", fixedPoints && SLOT_HEX.Length == 8,
                  moved.Count == 0 ? "all eight unchanged" : string.Join(" ", moved.ToArray()));
            float pr, pg, pb;
            ParseHex("#99B3E6", out pr, out pg, out pb);
            float L0, a0, b0;
            ToOklab(pr, pg, pb, out L0, out a0, out b0);
            SnapTint(ref pr, ref pg, ref pb);
            float L1, a1, b1;
            ToOklab(pr, pg, pb, out L1, out a1, out b1);
            double h0 = Math.Atan2(b0, a0) * 180.0 / Math.PI, h1 = Math.Atan2(b1, a1) * 180.0 / Math.PI;
            double c1 = Math.Sqrt((double)a1 * a1 + (double)b1 * b1);
            Check(r, "colour: the old pastel keeps its hue and is pulled into the band (lightness and chroma)",
                  L0 > TINT_L_MAX && L1 <= TINT_L_MAX + 0.005f && L1 >= TINT_L_MIN - 0.005f && c1 >= TINT_C_MIN - 0.01 && Math.Abs(h1 - h0) < 3.0,
                  "L " + L0.ToString("F3", INV) + "->" + L1.ToString("F3", INV) + " C " + c1.ToString("F3", INV) + " hue " + h0.ToString("F1", INV) + "->" + h1.ToString("F1", INV) + " " + ToHex(pr, pg, pb));
            float wr = 1f, wg = 1f, wb = 1f;
            SnapTint(ref wr, ref wg, ref wb);
            float Lw, aw, bw;
            ToOklab(wr, wg, wb, out Lw, out aw, out bw);
            Check(r, "colour: white has no hue to keep - it becomes the band's lightest grey",
                  Math.Abs(Lw - TINT_L_MAX) < 0.01f && Math.Sqrt((double)aw * aw + (double)bw * bw) < 0.01 && Math.Abs(wr - wg) < 0.02f && Math.Abs(wg - wb) < 0.02f,
                  ToHex(wr, wg, wb) + " L " + Lw.ToString("F3", INV));
            float xr, xg, xb;
            bool parse = ParseHex("#3987e5", out xr, out xg, out xb) && Math.Abs(xr - 0x39 / 255f) < 1e-4f && Math.Abs(xb - 0xe5 / 255f) < 1e-4f
                         && ParseHex("3987e5", out xr, out xg, out xb) && ParseHex("#fff", out xr, out xg, out xb) && xr == 1f
                         && ParseHex("#3987e5ff", out xr, out xg, out xb) && !ParseHex("nope", out xr, out xg, out xb) && !ParseHex("", out xr, out xg, out xb)
                         && ToHex(0x39 / 255f, 0x87 / 255f, 0xe5 / 255f) == "#3987e5";
            Check(r, "colour: hex parses with or without '#', short form and alpha, and round-trips", parse, "parse " + parse);
            bool lut = DIVERGE_HEX.Length == 2 * DIVERGE_STEPS + 1 && DIVERGE_HEX[DIVERGE_STEPS] == INK_HEX;
            float prevL = 2f;
            for (int i = DIVERGE_STEPS; lut && i >= 0; i--)
            {
                float cr, cg, cb, L, a, b;
                lut = ParseHex(DIVERGE_HEX[i], out cr, out cg, out cb);
                ToOklab(cr, cg, cb, out L, out a, out b);
                lut &= L < prevL;
                prevL = L;
            }
            prevL = 2f;
            for (int i = DIVERGE_STEPS; lut && i < DIVERGE_HEX.Length; i++)
            {
                float cr, cg, cb, L, a, b;
                lut = ParseHex(DIVERGE_HEX[i], out cr, out cg, out cb);
                ToOklab(cr, cg, cb, out L, out a, out b);
                lut &= L < prevL;
                prevL = L;
            }
            Check(r, "colour: the stat tint has thirteen steps, ink in the middle, lightness falling to both poles", lut, "steps " + DIVERGE_HEX.Length);
            var sc = new StatScale();
            sc.Add(10f); sc.Add(20f); sc.Add(30f);
            var small = new StatScale();
            small.Add(10f); small.Add(11f);
            var single = new StatScale();
            single.Add(42f);
            Check(r, "colour: a stat's step is its distance from the average towards the discovered extreme; a small spread stays near ink; one value is ink",
                  sc.Step(30f, false) == 6 && sc.Step(10f, false) == -6 && sc.Step(20f, false) == 0 && sc.Step(25f, false) == 3 && sc.Step(30f, true) == -6
                  && small.Step(11f, false) == 1 && small.Step(10f, false) == -1 && single.Step(42f, false) == 0 && sc.Step((float?)null, false) == 0,
                  "30:" + sc.Step(30f, false) + " 10:" + sc.Step(10f, false) + " 20:" + sc.Step(20f, false) + " 25:" + sc.Step(25f, false)
                  + " small 11:" + small.Step(11f, false) + " 10:" + small.Step(10f, false) + " single:" + single.Step(42f, false));
        }

        // -- helpers -------------------------------------------------------------

        /// <summary>The matcher as it would be without string awareness: the
        /// control that proves HOSTILE is hostile.</summary>
        private static int BlindMatch(string s, int open, char o, char c)
        {
            int depth = 0;
            for (int i = open; i < s.Length; i++)
            {
                if (s[i] == o) depth++;
                else if (s[i] == c) { depth--; if (depth == 0) return i; }
            }
            return -1;
        }

        private static string Ids(Envelope e)
        {
            var l = new List<string>();
            foreach (var p in e.Players) l.Add(p.Id);
            return string.Join(",", l.ToArray());
        }

        private static string Teams(Envelope e)
        {
            var l = new List<string>();
            foreach (var p in e.Players) l.Add(p.Team.ToString(INV));
            return string.Join(",", l.ToArray());
        }

        private static int Sc(Game g, string id) { int v; return g.Scores.TryGetValue(id, out v) ? v : -999; }

        private static int Gold(Envelope e, string id) { int v; return e.Gold.TryGetValue(id, out v) ? v : -999; }

        private static bool Rt(Envelope e, string id, float? before, float? after, float delta)
        {
            RatingEntry x;
            if (!e.Rating.TryGetValue(id, out x) || x == null) return false;
            return Same(x.Before, before) && Same(x.After, after) && Math.Abs(x.Delta - delta) < 1e-3f;
        }

        private static bool Same(float? a, float? b)
            => a.HasValue == b.HasValue && (!a.HasValue || Math.Abs(a.Value - b.Value) < 1e-3f);

        private static string RatingText(Envelope e, string id)
        {
            RatingEntry x;
            if (!e.Rating.TryGetValue(id, out x) || x == null) return "none";
            return (x.Before.HasValue ? x.Before.Value.ToString(INV) : "null") + "->"
                   + (x.After.HasValue ? x.After.Value.ToString(INV) : "null") + " (" + x.Delta.ToString(INV) + ")";
        }

        private static string Scores(Envelope e)
        {
            var sb = new StringBuilder();
            foreach (var g in e.Games)
            {
                if (sb.Length > 0) sb.Append(" | ");
                foreach (var id in Sorted(g.Scores.Keys)) sb.Append(id.Substring(id.Length - 1)).Append('=').Append(g.Scores[id]).Append(' ');
            }
            return sb.ToString().Trim();
        }

        private static string PickText(Game g)
        {
            var l = new List<string>();
            foreach (var p in g.Picks) l.Add(p.Id.Substring(p.Id.Length - 1) + ":" + p.Card);
            return string.Join(",", l.ToArray());
        }

        private static List<string> Sorted(IEnumerable<string> xs)
        {
            var l = new List<string>(xs);
            l.Sort(StringComparer.Ordinal);
            return l;
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
