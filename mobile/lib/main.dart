// NEXORA CRM — Flutter starter shell (Android/iOS) wired to Django /api/v1/.
// Starter only: lists leads from the real API with a Token. Offline sync / full app is a follow-on.
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
void main() => runApp(const NexoraApp());
class NexoraApp extends StatelessWidget {
  const NexoraApp({super.key});
  @override Widget build(BuildContext context) => MaterialApp(
    title: 'NEXORA CRM', theme: ThemeData.dark(),
    home: const LeadsPage());
}
class LeadsPage extends StatefulWidget { const LeadsPage({super.key}); @override State<LeadsPage> createState() => _LeadsPageState(); }
class _LeadsPageState extends State<LeadsPage> {
  List leads = []; String status = 'Enter your API token (POST /api/v1/token/) then tap Load.';
  final tokenCtrl = TextEditingController();
  Future<void> load() async {
    final r = await http.get(Uri.parse('http://10.0.2.2:8000/api/v1/leads/'),
      headers: {'Authorization': 'Token ${tokenCtrl.text.trim()}'});
    if (r.statusCode == 200) { setState(() { leads = jsonDecode(r.body)['results']; status = 'Loaded ${leads.length} leads'; }); }
    else { setState(() => status = 'API ${r.statusCode} — check token / server'); }
  }
  @override Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('NEXORA CRM — Leads')),
    body: Padding(padding: const EdgeInsets.all(16), child: Column(children: [
      TextField(controller: tokenCtrl, decoration: const InputDecoration(labelText: 'API Token')),
      ElevatedButton(onPressed: load, child: const Text('Load leads')),
      Text(status),
      Expanded(child: ListView(children: leads.map((l) => ListTile(title: Text(l['name'] ?? ''), subtitle: Text('${l['email'] ?? ''} — ${l['status'] ?? ''}'))).toList())),
    ])));
}
